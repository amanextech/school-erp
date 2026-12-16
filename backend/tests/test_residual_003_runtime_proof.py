"""Runtime proof for findings that had no targeted execution."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from sqlalchemy import text

import tests.org_support as sup
from app.academics.models import SchoolAcademicConfig
from tests.org_support import Sessions
from tests.test_residual_002_governance_documents import GOV_PERMS
from tests.test_residual_003_remediation import (
    FUTURE,
    PAST,
    TODAY,
    Env,
    _bulk,
    _plan,
    _row,
    iso,
)

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]


def test_f09_default_capacity_keeps_zero_distinct_from_missing(sessions: Sessions) -> None:
    env = Env(sessions, "F09")
    cfg = env.config("CFGF09", PAST)
    year = env.year("YF09", PAST, TODAY + timedelta(days=200), cfg["id"])
    env.lifecycle(year["id"], "ACTIVATE")
    params = {"academic_year_id": year["id"], "class_id": cfg["classes"][0]["id"], "as_of_date": iso(TODAY)}

    def resolved() -> tuple:
        body = env.get("/capacity-resolution", **params)
        return body["resolved_capacity"], body["source_kind"], body["is_authoritative"]

    missing = resolved()
    assert missing[0] is None, missing
    env.post(
        f"{env.org_url}/school-settings",
        {"setting_key": "default_section_capacity", "scope_type": "SCHOOL", "school_id": env.s1.id,
         "value_json": {"value": 30}, "effective_from": iso(TODAY), "change_reason": "Default intake"},
        201,
    )
    assert resolved() == (30, "SCHOOL_DEFAULT_SETTING", False)
    plan = env.post(
        "/capacity-plans",
        {"academic_year_id": year["id"], "config_id": cfg["id"], "scope_level": "CLASS",
         "class_id": cfg["classes"][0]["id"], "planned_capacity": 0, "effective_from": iso(TODAY),
         "effective_to": year["ends_on"]},
        201,
    ).json()
    env.post(f"/capacity-plans/{plan['id']}/approve", {"expected_row_version": plan["row_version"]}, 200)
    assert resolved() == (0, "APPROVED_CAPACITY_PLAN", True)  # zero never falls back to the default


def test_f11_swapping_the_configuration_of_an_active_year_locks_the_new_one(sessions: Sessions) -> None:
    env = Env(sessions, "F11")
    first = env.config("CFGF11", PAST)
    year = env.year("YF11", PAST, TODAY + timedelta(days=200), first["id"])
    env.lifecycle(year["id"], "ACTIVATE")
    second = env.config("CFGF11B", PAST)
    assert _row(sessions, SchoolAcademicConfig, second["id"]).is_locked_for_history is False
    current = env.get(f"/academic-years/{year['id']}")
    r = env.cm.patch(
        f"{env.base}/academic-years/{year['id']}",
        headers=env.hm,
        json={"expected_row_version": current["row_version"], "academic_config_id": second["id"]},
    )
    assert r.status_code == 200, r.text
    assert _row(sessions, SchoolAcademicConfig, first["id"]).is_locked_for_history is True
    assert _row(sessions, SchoolAcademicConfig, second["id"]).is_locked_for_history is True


def test_f21_only_a_current_assignment_grants_facility_reads(sessions: Sessions) -> None:
    env = Env(sessions, "F21")

    def campus(code: str, start) -> int:
        row = env.post("/campuses", {"campus_code": code, "name": code, "starts_on": iso(start)}, 201).json()
        return row["id"]

    current, future, ended = campus("CUR", PAST), campus("FUT", FUTURE), campus("END", PAST)
    sup.sql(sessions, "UPDATE school_campus_assignment SET ends_on = :d WHERE campus_id = :c", d=TODAY, c=ended)
    for campus_id, expected in ((current, 200), (future, 403), (ended, 403)):
        r = env.cm.get(f"{env.org_url}/campuses/{campus_id}/facilities", headers=env.hm)
        assert r.status_code == expected, (campus_id, r.status_code, r.text)


def test_f43_progression_rules_cannot_be_backdated_on_a_locked_configuration(sessions: Sessions) -> None:
    env = Env(sessions, "F43")
    cfg = env.config("CFGF43", PAST)
    year = env.year("YF43", PAST, TODAY + timedelta(days=200), cfg["id"])
    env.lifecycle(year["id"], "ACTIVATE")
    classes = cfg["classes"]

    def rule(start, status: int):
        return env.post(
            "/academic-progression-rules",
            {"config_id": cfg["id"], "rule_name": "Promote", "source_class_id": classes[0]["id"],
             "outcome_type": "PROMOTE", "target_class_id": classes[1]["id"], "effective_from": iso(start)},
            status,
        )

    rule(PAST, 409)
    count = sup.sql(sessions, "SELECT COUNT(*) FROM academic_progression_rule WHERE organization_id = :o", o=env.org_id)
    assert count[0][0] == 0
    rule(TODAY, 201)


def _version(sessions: Sessions, config_id: int) -> int:
    return _row(sessions, SchoolAcademicConfig, config_id).row_version


CATEGORIES = (
    "CONFIG_HIERARCHY", "MEDIUM_ASSIGNMENTS", "CURRICULUM_OFFERINGS", "SUBJECT_GROUPS", "CAMPUS_ASSOCIATIONS",
    "FACILITY_ASSOCIATIONS", "ACADEMIC_TERMS", "WORKING_PATTERNS", "CAPACITY_PLANS", "PROGRESSION_RULES",
)


def test_f05_f38_all_ten_categories_roll_over_and_activate(sessions: Sessions) -> None:
    env = Env(sessions, "ALL10")
    start, end = TODAY - timedelta(days=60), TODAY + timedelta(days=100)
    next_start, next_end = end + timedelta(days=1), end + timedelta(days=365)

    campus = env.post("/campuses", {"campus_code": "MAIN", "name": "Main", "starts_on": iso(start)}, 201).json()
    facility = env.post(
        f"{env.org_url}/campuses/{campus['id']}/facilities",
        {"facility_code": "R1", "name": "Room 1", "facility_type": "CLASSROOM", "physical_capacity": 40},
        201,
    ).json()
    cfg = env.config("CFGALL", start, activate=False)
    cfg_url = f"/academic-configs/{cfg['id']}"
    class_id, next_class = cfg["classes"][0]["id"], cfg["classes"][1]["id"]
    section = cfg["sections"][0]["id"]
    medium = env.post("/teaching-mediums", {"medium_code": "EN", "name": "English", "is_default": True}, 201).json()
    env.post(f"{cfg_url}/medium-assignments", {"medium_id": medium["id"], "target_kind": "CONFIG"}, 201)
    subject = env.post("/subjects", {"subject_code": "MAT", "name": "Maths", "category": "CORE"}, 201).json()
    offering = env.post(
        f"{cfg_url}/curriculum-offerings", {"subject_id": subject["id"], "class_id": class_id}, 201
    ).json()
    group = env.post(f"{cfg_url}/subject-groups", {"group_code": "G1", "name": "Group", "class_id": class_id}, 201).json()
    env.post(f"{cfg_url}/subject-groups/{group['id']}/items", {"offering_id": offering["id"]}, 201)
    env.post(
        f"{cfg_url}/campus-associations",
        {"target_kind": "CONFIG", "campus_id": campus["id"], "effective_from": iso(start)},
        201,
    )
    env.post(
        f"{cfg_url}/facility-associations",
        {"target_kind": "SECTION", "section_id": section, "campus_id": campus["id"], "facility_id": facility["id"],
         "effective_from": iso(start)},
        201,
    )
    env.post(f"{cfg_url}/activate", {"expected_row_version": _version(sessions, cfg["id"])}, 200)
    year = env.year("YALL", start, end, cfg["id"])
    env.post(
        f"/academic-years/{year['id']}/terms",
        {"term_code": "T1", "name": "Term 1", "starts_on": iso(start), "ends_on": iso(end)},
        201,
    )
    env.lifecycle(year["id"], "ACTIVATE")
    pattern = env.post(
        "/working-patterns",
        {"pattern_code": "WK", "name": "Week", "pattern_type": "WEEKLY",
         "weekdays": ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"], "academic_year_id": year["id"],
         "effective_from": iso(TODAY)},
        201,
    ).json()
    env.post(f"/working-patterns/{pattern['id']}/activate", {"expected_row_version": pattern["row_version"]}, 200)
    plan = _plan(env, year, cfg, class_id, 35, TODAY)
    env.post(f"/capacity-plans/{plan['id']}/approve", {"expected_row_version": plan["row_version"]}, 200)
    rule = env.post(
        "/academic-progression-rules",
        {"config_id": cfg["id"], "rule_name": "Promote", "source_class_id": class_id, "outcome_type": "PROMOTE",
         "target_class_id": next_class, "requires_approval": True, "criteria_json": {"min_attendance_pct": 75},
         "effective_from": iso(TODAY)},
        201,
    ).json()
    env.post(f"/academic-progression-rules/{rule['id']}/activate", {"expected_row_version": rule["row_version"]}, 200)

    tables = (
        "school_academic_config", "academic_year", "academic_term", "academic_medium_assignment",
        "curriculum_offering", "subject_group", "subject_group_item", "academic_campus_association",
        "academic_facility_association", "school_working_pattern", "academic_capacity_plan",
        "academic_progression_rule",
    )

    def snapshot() -> dict:
        return {
            t: sup.sql(sessions, f"SELECT * FROM {t} WHERE organization_id = :o ORDER BY id", o=env.org_id)
            for t in tables
        }

    before = snapshot()
    request = {
        "source_academic_year_id": year["id"], "source_config_id": cfg["id"],
        "destination_year_code": "YNEXT", "destination_year_name": "Next",
        "destination_starts_on": iso(next_start), "destination_ends_on": iso(next_end),
        "destination_config_code": "CFGNEXT", "destination_config_name": "Next",
        "selected_categories": list(CATEGORIES),
    }
    preview = env.post("/academic-rollovers/preview", request, 200).json()
    assert snapshot() == before, "preview must not change anything"

    run = env.post("/academic-rollovers", {**request, "idempotency_key": "all10"}, 201).json()
    after = snapshot()
    for table in tables:
        assert set(before[table]) <= set(after[table]), f"{table}: source rows changed"
        assert len(after[table]) > len(before[table]), f"{table}: nothing was copied ({preview['eligible_counts']})"

    dst_cfg, dst_year = run["destination_config_id"], run["destination_academic_year_id"]
    copied_rule = sup.sql(
        sessions,
        "SELECT requires_approval, criteria_json, target_class_id FROM academic_progression_rule WHERE config_id = :c",
        c=dst_cfg,
    )
    assert len(copied_rule) == 1 and copied_rule[0][0] and "75" in copied_rule[0][1] and copied_rule[0][2], copied_rule

    env.post(f"/academic-configs/{dst_cfg}/activate", {"expected_row_version": _version(sessions, dst_cfg)}, 200)
    env.lifecycle(dst_year, "ACTIVATE")
    plans = env.get("/capacity-plans", academic_year_id=dst_year)["items"]
    assert [p["status"] for p in plans] == ["DRAFT"], plans
    edited = env.cm.patch(
        f"{env.base}/capacity-plans/{plans[0]['id']}",
        headers=env.hm,
        json={"expected_row_version": plans[0]["row_version"], "planned_capacity": 41},
    )
    assert edited.status_code == 200, edited.text
    env.post(f"/capacity-plans/{plans[0]['id']}/approve", {"expected_row_version": edited.json()["row_version"]}, 200)
    dst_class = plans[0]["class_id"]
    for day in (next_start, next_end):
        body = env.get("/capacity-resolution", academic_year_id=dst_year, class_id=dst_class, as_of_date=iso(day))
        assert body["resolved_capacity"] == 41 and body["is_authoritative"] is True, (day, body)

    replay = env.post("/academic-rollovers", {**request, "idempotency_key": "all10"}, 201).json()
    assert replay["destination_config_id"] == dst_cfg


def test_f22_concurrent_retirement_and_association_leave_consistent_state(sessions: Sessions) -> None:
    env = Env(sessions, "F22")
    campus = env.post("/campuses", {"campus_code": "C", "name": "C", "starts_on": iso(PAST)}, 201).json()
    url = f"{env.org_url}/campuses/{campus['id']}/facilities"
    cfg = env.config("CFGF22", PAST, activate=False)
    for attempt in range(3):
        facility = env.post(
            url, {"facility_code": f"R{attempt}", "name": "R", "facility_type": "CLASSROOM", "physical_capacity": 40}, 201
        ).json()
        barrier = threading.Barrier(2)

        def associate():
            barrier.wait(5)
            return env.post(
                f"/academic-configs/{cfg['id']}/facility-associations",
                {"target_kind": "SECTION", "section_id": cfg["sections"][attempt]["id"], "campus_id": campus["id"],
                 "facility_id": facility["id"], "effective_from": iso(TODAY)},
            )

        def retire():
            barrier.wait(5)
            return env.cm.patch(
                f"{url}/{facility['id']}",
                headers=env.hm,
                json={"expected_row_version": facility["row_version"], "status": "RETIRED"},
            )

        with ThreadPoolExecutor(2) as pool:
            a, r = pool.submit(associate), pool.submit(retire)
            associated, retired = a.result(), r.result()
        status = sup.sql(sessions, "SELECT status FROM campus_facility WHERE id = :i", i=facility["id"])[0][0]
        links = sup.sql(
            sessions, "SELECT COUNT(*) FROM academic_facility_association WHERE facility_id = :i", i=facility["id"]
        )[0][0]
        assert links == (1 if associated.status_code == 201 else 0), (associated.text, links)
        assert (status == "RETIRED") == (retired.status_code == 200), (retired.text, status)
        assert not (status == "RETIRED" and links), "a retired facility must not carry a live association"


def test_f28_concurrent_department_imports_create_one_department(sessions: Sessions) -> None:
    env = Env(sessions, "F28")
    barrier = threading.Barrier(2)

    def load(key: str):
        barrier.wait(5)
        return _bulk(env, "execute", "ACADEMIC_DEPARTMENT", "department_code,name\nSCI,Science\n", key)

    with ThreadPoolExecutor(2) as pool:
        responses = [f.result() for f in (pool.submit(load, "f28-a"), pool.submit(load, "f28-b"))]
    assert all(r.status_code < 500 for r in responses), [r.text for r in responses]
    assert any(r.status_code == 201 for r in responses), [r.text for r in responses]
    count = sup.sql(sessions, "SELECT COUNT(*) FROM academic_department WHERE organization_id = :o AND UPPER(department_code) = 'SCI'", o=env.org_id)
    assert count[0][0] == 1


def test_f15_school_rule_takes_precedence_over_trust_rule(sessions: Sessions) -> None:
    env = Env(sessions, "F15")
    cfg = env.config("CFGF15", PAST)
    year = env.year("YF15", PAST, TODAY + timedelta(days=200), cfg["id"])
    env.lifecycle(year["id"], "ACTIVATE")

    def rule(code: str, **scope) -> None:
        row = env.post(
            f"{env.org_url}/approval-policy-rules",
            {**scope, "rule_code": code, "target_kind": "CAPACITY_PLAN", "action_code": "APPROVE",
             "create_permission": "academic.manage", "approve_permission": "academic_capacity.approve",
             "effective_from": iso(TODAY), "change_reason": code},
            201, client=env.admin, headers=env.ha,
        ).json()
        env.post(f"{env.org_url}/approval-policy-rules/{row['id']}/activate",
                 {"expected_row_version": row["row_version"]}, 200, client=env.admin, headers=env.ha)

    rule("SCHOOL_GATE", scope_type="SCHOOL", school_id=env.s1.id)
    rule("TRUST_GATE", scope_type="TENANT")  # newer, but broader
    plan = _plan(env, year, cfg, cfg["classes"][0]["id"], 30, TODAY)
    plan = env.post(f"/capacity-plans/{plan['id']}/submit", {"expected_row_version": plan["row_version"]}, 200).json()
    used = sup.sql(sessions, "SELECT request_type FROM approval_request WHERE id = :i", i=plan["approval_request_id"])
    assert used[0][0] == "SCHOOL_GATE"


def test_f19_campus_plans_do_not_leak_and_every_broader_constraint_is_returned(sessions: Sessions) -> None:
    env = Env(sessions, "F19B")
    a, b = (
        env.post("/campuses", {"campus_code": c, "name": c, "starts_on": iso(PAST)}, 201).json()["id"]
        for c in ("A", "B")
    )
    cfg = env.config("CFGF19B", PAST)
    year = env.year("YF19B", PAST, TODAY + timedelta(days=200), cfg["id"])
    env.lifecycle(year["id"], "ACTIVATE")
    klass = cfg["classes"][0]["id"]
    section = next(s["id"] for s in cfg["sections"] if s["class_id"] == klass)

    def approved(scope: str, capacity: int, **extra) -> int:
        row = env.post(
            "/capacity-plans",
            {"academic_year_id": year["id"], "config_id": cfg["id"], "scope_level": scope,
             "planned_capacity": capacity, "effective_from": iso(TODAY), "effective_to": year["ends_on"], **extra},
            201,
        ).json()
        env.post(f"/capacity-plans/{row['id']}/approve", {"expected_row_version": row["row_version"]}, 200)
        return row["id"]

    school = approved("SCHOOL", 500)
    class_a = approved("CLASS", 90, class_id=klass, campus_id=a)
    own = approved("SECTION", 30, section_id=section, campus_id=a)

    def resolve(campus_id: int) -> dict:
        return env.get("/capacity-resolution", academic_year_id=year["id"], section_id=section,
                       campus_id=campus_id, as_of_date=iso(TODAY))

    at_a = resolve(a)
    assert at_a["resolved_capacity"] == 30 and at_a["plan_id"] == own
    assert [c["plan_id"] for c in at_a["broader_approved_constraints"]] == [class_a, school]
    at_b = resolve(b)
    assert at_b["plan_id"] not in (own, class_a) and at_b["resolved_capacity"] != 30, at_b
    assert not {own, class_a} & {c["plan_id"] for c in at_b["broader_approved_constraints"]}, at_b


def test_f14_retired_department_and_medium_are_not_cloned(sessions: Sessions) -> None:
    env = Env(sessions, "F14")
    medium = env.post("/teaching-mediums", {"medium_code": "OLD", "name": "Old", "is_default": False}, 201).json()
    cfg = env.config("CFGF14", PAST, activate=False)
    env.post(f"/academic-configs/{cfg['id']}/medium-assignments",
             {"medium_id": medium["id"], "target_kind": "CONFIG"}, 201)
    year = env.year("YF14", PAST, TODAY + timedelta(days=100), cfg["id"])
    used = sup.sql(
        sessions,
        "SELECT department_id FROM academic_class WHERE config_id = :c AND department_id IS NOT NULL "
        "UNION SELECT department_id FROM academic_stream WHERE config_id = :c AND department_id IS NOT NULL",
        c=cfg["id"],
    )
    if not used:
        department = env.post("/academic-departments", {"department_code": "SCI", "name": "Science"}, 201).json()
        sup.sql(sessions, "UPDATE academic_class SET department_id = :d WHERE id = :i",
                d=department["id"], i=cfg["classes"][0]["id"])
        used = [(department["id"],)]
    department_id = used[0][0]
    sup.sql(sessions, "UPDATE academic_department SET status = 'INACTIVE' WHERE id = :i", i=department_id)
    sup.sql(sessions, "UPDATE teaching_medium SET status = 'RETIRED' WHERE id = :i", i=medium["id"])

    request = {
        "source_academic_year_id": year["id"], "source_config_id": cfg["id"],
        "destination_year_code": "YF14N", "destination_year_name": "Next",
        "destination_starts_on": iso(TODAY + timedelta(days=101)),
        "destination_ends_on": iso(TODAY + timedelta(days=400)),
        "destination_config_code": "CFGF14N", "destination_config_name": "Next",
        "selected_categories": ["CONFIG_HIERARCHY", "MEDIUM_ASSIGNMENTS"],
    }
    preview = env.post("/academic-rollovers/preview", request, 200).json()
    assert preview["eligible_counts"]["medium_assignments"] == 0, preview
    run = env.post("/academic-rollovers", {**request, "idempotency_key": "f14"}, 201).json()
    destination = run["destination_config_id"]

    def count(table: str, config_id: int, extra: str = "") -> int:
        return sup.sql(sessions, f"SELECT COUNT(*) FROM {table} WHERE config_id = :c {extra}", c=config_id)[0][0]

    dropped = f"AND department_id = {department_id}"
    assert count("academic_class", destination, dropped) + count("academic_stream", destination, dropped) == 0
    assert count("academic_class", cfg["id"], dropped) + count("academic_stream", cfg["id"], dropped) > 0
    assert count("academic_class", destination) == count("academic_class", cfg["id"])
    assert count("academic_medium_assignment", destination) == 0
    assert count("academic_medium_assignment", cfg["id"]) == 1


def test_f31_f32_group_lineage_and_reactivation_of_medium_assignment_and_group(sessions: Sessions) -> None:
    env = Env(sessions, "F32")
    cfg = env.config("CFGF32", PAST, activate=False)
    url = f"/academic-configs/{cfg['id']}"
    first, second = cfg["classes"][0]["id"], cfg["classes"][1]["id"]
    subject = env.post("/subjects", {"subject_code": "PHY", "name": "Physics", "category": "CORE"}, 201).json()
    section = next(s["id"] for s in cfg["sections"] if s["class_id"] == first)
    offering = env.post(f"{url}/curriculum-offerings", {"subject_id": subject["id"], "section_id": section}, 201).json()
    foreign = env.post(f"{url}/subject-groups", {"group_code": "G2", "name": "Other", "class_id": second}, 201).json()
    r = env.post(f"{url}/subject-groups/{foreign['id']}/items", {"offering_id": offering["id"]})
    assert r.status_code == 422, r.text

    group = env.post(f"{url}/subject-groups", {"group_code": "G1", "name": "Group", "class_id": first}, 201).json()
    env.post(f"{url}/subject-groups/{group['id']}/retire", {"expected_row_version": group["row_version"]}, 200)
    again = env.post(f"{url}/subject-groups", {"group_code": "G1", "name": "Again", "class_id": first}, 201).json()
    assert again["status"] == "ACTIVE" and again["name"] == "Again", again

    medium = env.post("/teaching-mediums", {"medium_code": "EN", "name": "English", "is_default": True}, 201).json()
    body = {"medium_id": medium["id"], "target_kind": "CONFIG"}
    assigned = env.post(f"{url}/medium-assignments", body, 201).json()
    env.post(f"{url}/medium-assignments/{assigned['id']}/retire",
             {"expected_row_version": assigned["row_version"]}, 200)
    restored = env.post(f"{url}/medium-assignments", body, 201).json()
    assert restored["status"] == "ACTIVE", restored


@pytest.mark.parametrize(
    "path,body,table",
    [
        ("/affiliations",
         {"record_kind": "AFFILIATION", "authority_name": "Board", "affiliation_number": "R",
          "effective_from": iso(TODAY), "change_reason": "x"}, "school_affiliation"),
        ("/branding-profiles",
         {"profile_name": "Blocked", "effective_from": iso(TODAY), "change_reason": "x"},
         "institutional_branding_profile"),
        ("/committee-people", {"full_name": "Blocked Person", "person_type": "EXTERNAL_PERSON"}, "institutional_person"),
    ],
)
def test_f49_revocation_is_ordered_with_writes_in_each_module(sessions: Sessions, path, body, table) -> None:
    env = Env(sessions, "F49M", GOV_PERMS)
    migrator = sessions.kw["info"]["migrator"]
    outcome: dict[str, object] = {}
    with migrator() as holder, holder.begin():
        holder.execute(text("SELECT id FROM organization WHERE id = :o FOR UPDATE"), {"o": env.org_id})
        holder.execute(text("UPDATE role_assignment SET status = 'REVOKED' WHERE membership_id = :m"),
                       {"m": env.mgr.membership.id})
        worker = sup.start(lambda: outcome.update(response=env.post(path, body)))
        worker.join(2)
        blocked = worker.is_alive()
    worker.join(30)
    response = outcome["response"]
    assert blocked is True, (response.status_code, response.text)
    assert response.status_code in (401, 403, 409), response.text
    assert sup.sql(sessions, f"SELECT COUNT(*) FROM {table} WHERE organization_id = :o", o=env.org_id)[0][0] == 0
