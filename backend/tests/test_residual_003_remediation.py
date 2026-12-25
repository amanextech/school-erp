"""SCHOOL-FOUNDATION-FINAL-RESIDUAL-REMEDIATION-003: runtime proof for the residual defects.

Actors use their own session cookie and workspace token. A refusal is followed by a check that
the protected record did not change. Past history that no service can now create (it refuses
backdating) is arranged with the migration identity and says so where it happens.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import threading

import pytest
from sqlalchemy import func, select, text

from app.academics.models import AcademicDepartment
from app.academics.planning_models import AcademicCapacityPlan
from app.approvals.models import ApprovalDecision, ApprovalRequest
from app.branding.models import InstitutionalBrandingProfile
from app.db.transaction import run_with_transient_retry
from app.documents.models import InstitutionalDocument, InstitutionalDocumentLink
from app.documents.storage import LocalTempStorageBackend, configure_malware_scanner, configure_storage_backend
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_residual_002_governance_documents import GOV_PERMS, PDF_BYTES, _actor, _client, _row, _ws
from tests.test_trust_api import _client_for
from tests.business_date import business_today

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]

TODAY = business_today()
PAST = TODAY - timedelta(days=60)
FUTURE = TODAY + timedelta(days=30)

SCHOOL_PERMS = (
    "role.view",
    "school.view",
    "campus.view",
    "campus.manage",
    "campus_assignment.manage",
    "academic.view",
    "academic.manage",
    "academic_calendar.manage",
    "academic_capacity.approve",
    "academic_progression.manage",
    "policy.view",
    "policy.manage",
    "numbering.view",
    "numbering.manage",
    "branding.view",
    "branding.manage",
)


def iso(value: date) -> str:
    return value.isoformat()


class Env:
    """One organization, one School administrator of School 1, and the Trust administrator."""

    def __init__(self, sessions: Sessions, label: str, perms=None) -> None:
        self.sessions = sessions
        self.tenant = sup.make_tenant(sessions, label)
        self.org_id = self.tenant.organization.id
        self.s1, self.s2 = self.tenant.schools
        self.org_url = f"/api/v1/organizations/{self.org_id}"
        self.base = f"{self.org_url}/schools/{self.s1.id}"
        self.mgr, self.cm, self.hm = _actor(sessions, self.tenant, f"{label}_mgr".lower(), perms or SCHOOL_PERMS, self.s1)
        self.admin = _client(sessions, self.tenant.admin.user_id, f"{label}-admin")
        self.ha = _ws(self.admin, self.org_id)

    def post(self, path: str, body: dict, status: int | None = None, client=None, headers=None):
        url = path if path.startswith("/api/") else f"{self.base}{path}"
        r = (client or self.cm).post(url, headers=headers or self.hm, json=body)
        if status is not None:
            assert r.status_code == status, f"POST {path}: {r.status_code} {r.text}"
        return r

    def get(self, path: str, expect: int = 200, **params):
        url = path if path.startswith("/api/") else f"{self.base}{path}"
        r = self.cm.get(url, headers=self.hm, params=params)
        assert r.status_code == expect, f"GET {path}: {r.status_code} {r.text}"
        return r.json() if expect < 300 else r

    def config(self, code: str, effective_from: date, *, activate: bool = True) -> dict:
        boards = {b["board_code"]: b for b in self.get("/academic-boards")["items"]}
        template = boards["CBSE"]["templates"][0]["latest_version_id"]
        cfg = self.post(
            "/academic-configs/from-template",
            {"template_version_id": template, "config_code": code, "name": code, "effective_from": iso(effective_from)},
            201,
        ).json()
        if activate:
            self.post(f"/academic-configs/{cfg['id']}/activate", {"expected_row_version": cfg["row_version"]}, 200)
        return {**cfg, **self.get(f"/academic-configs/{cfg['id']}")}

    def year(self, code: str, start: date, end: date, config_id: int | None = None) -> dict:
        body = {"year_code": code, "name": code, "starts_on": iso(start), "ends_on": iso(end)}
        if config_id is not None:
            body["academic_config_id"] = config_id
        return self.post("/academic-years", body, 201).json()

    def lifecycle(self, year_id: int, action: str) -> dict:
        row = self.get(f"/academic-years/{year_id}")
        return self.post(
            f"/academic-years/{year_id}/lifecycle",
            {"action": action, "expected_row_version": row["row_version"]},
            200,
        ).json()


# ── D-01: authority configuration is never backdated ─────────────────────────────────────────


def test_d01_backdated_trust_setting_and_policy_are_refused_and_history_is_unchanged(sessions: Sessions) -> None:
    env = Env(sessions, "D01")
    settings_url = f"{env.org_url}/school-settings"

    def setting(value: int, start: date, status: int, **extra):
        return env.post(
            settings_url,
            {
                "setting_key": "default_section_capacity",
                "scope_type": "TENANT",
                "value_json": {"value": value},
                "allow_school_override": False,
                "effective_from": iso(start),
                "change_reason": "Trust capacity",
                **extra,
            },
            status,
            client=env.admin,
            headers=env.ha,
        )

    first = setting(30, TODAY, 201).json()
    # Arrange sixty days of history that no service can now create.
    sup.sql(sessions, "UPDATE school_setting SET effective_from = :d WHERE id = :i", d=PAST, i=first["id"])
    probe = TODAY - timedelta(days=10)

    def historical():
        r = env.admin.get(f"{settings_url}/resolve", headers=env.ha, params={"as_of": iso(probe)})
        assert r.status_code == 200, r.text
        return r.json()["settings"]["default_section_capacity"]

    before = historical()
    assert before["value"] == 30
    setting(55, probe - timedelta(days=5), 422)
    setting(55, TODAY - timedelta(days=1), 422)
    setting(55, TODAY - timedelta(days=1), 422, setting_id=first["id"], expected_row_version=first["row_version"])
    assert historical() == before

    definitions = env.admin.get(f"{env.org_url}/policy-definitions", headers=env.ha)
    assert definitions.status_code == 200, definitions.text
    definition = definitions.json()["items"][0]
    policies_url = f"{env.org_url}/policies"
    draft = env.post(
        policies_url,
        {
            "policy_code": definition["policy_code"],
            "scope_type": "TENANT",
            "value_json": definition["default_value_json"],
            "is_mandatory": True,
            "effective_from": iso(PAST),
            "change_reason": "Backdated mandatory rule",
        },
        None,
        client=env.admin,
        headers=env.ha,
    )
    resolve_params = {"policy_code": definition["policy_code"], "as_of": iso(probe)}
    resolved_before = env.admin.get(f"{policies_url}/resolve", headers=env.ha, params=resolve_params).json()
    if draft.status_code == 201:
        row = draft.json()
        env.post(
            f"{policies_url}/{row['id']}/activate",
            {"expected_row_version": row["row_version"]},
            422,
            client=env.admin,
            headers=env.ha,
        )
    else:
        assert draft.status_code == 422, draft.text
    resolved_after = env.admin.get(f"{policies_url}/resolve", headers=env.ha, params=resolve_params).json()
    assert resolved_after == resolved_before


def test_d05_settings_cancelling_a_future_replacement_leaves_no_gap(sessions: Sessions) -> None:
    env = Env(sessions, "D05s")
    url = f"{env.org_url}/school-settings"
    body = {
        "setting_key": "default_section_capacity",
        "scope_type": "TENANT",
        "value_json": {"value": 30},
        "effective_from": iso(TODAY),
        "change_reason": "Base",
    }
    first = env.post(url, body, 201, client=env.admin, headers=env.ha).json()
    sup.sql(sessions, "UPDATE school_setting SET effective_from = :d WHERE id = :i", d=PAST, i=first["id"])
    second = env.post(
        url,
        {**body, "value_json": {"value": 45}, "effective_from": iso(FUTURE),
         "setting_id": first["id"], "expected_row_version": first["row_version"]},
        201,
        client=env.admin,
        headers=env.ha,
    ).json()
    env.post(
        f"{url}/{second['id']}/retire",
        {"expected_row_version": second["row_version"], "change_reason": "Withdrawn"},
        200,
        client=env.admin,
        headers=env.ha,
    )
    for as_of in (TODAY, FUTURE, FUTURE + timedelta(days=200)):
        r = env.admin.get(f"{url}/resolve", headers=env.ha, params={"as_of": iso(as_of)})
        assert r.json()["settings"]["default_section_capacity"]["value"] == 30, (as_of, r.text)


# ── D-02 / F-13: closed and archived years ───────────────────────────────────────────────────


def test_d02_f13_working_day_history_survives_close_and_archive(sessions: Sessions) -> None:
    env = Env(sessions, "D02")
    cfg = env.config("CFGD02", PAST)
    year = env.year("YD02", PAST, TODAY + timedelta(days=200), cfg["id"])
    env.lifecycle(year["id"], "ACTIVATE")
    every_day = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]

    def pattern(code: str, start: date, days, **extra) -> dict:
        return env.post(
            "/working-patterns",
            {"pattern_code": code, "name": code, "pattern_type": "WEEKLY", "weekdays": days,
             "academic_year_id": year["id"], "effective_from": iso(start), **extra},
            201,
        ).json()

    stale = pattern("PAST", PAST, every_day[:5])
    env.post(f"/working-patterns/{stale['id']}/activate", {"expected_row_version": stale["row_version"]}, 409)
    live = pattern("LIVE", TODAY, every_day)
    env.post(f"/working-patterns/{live['id']}/activate", {"expected_row_version": live["row_version"]}, 200)
    shift = env.post(
        "/shifts",
        {"shift_code": "AM", "name": "Morning", "start_time_local": "07:30", "end_time_local": "13:30",
         "effective_from": iso(TODAY)},
        201,
    ).json()
    env.post(f"/shifts/{shift['id']}/activate", {"expected_row_version": shift["row_version"]}, 200)

    def resolved() -> dict:
        body = env.get("/working-day-resolution", target_date=iso(TODAY))
        return {k: body[k] for k in ("is_working_day", "resolution_source", "working_pattern_id", "operating_windows")}

    before = resolved()
    assert before["working_pattern_id"] == live["id"] and before["is_working_day"] is True
    env.lifecycle(year["id"], "CLOSE")
    assert resolved() == before
    r = env.post(
        "/working-patterns",
        {"pattern_code": "CLOSEDY", "name": "x", "pattern_type": "WEEKLY", "weekdays": every_day,
         "academic_year_id": year["id"], "effective_from": iso(FUTURE)},
    )
    assert r.status_code == 409, r.text
    env.lifecycle(year["id"], "ARCHIVE")
    assert resolved() == before


# ── D-03: a future renewal does not end the current affiliation early ────────────────────────


def test_d03_future_renewal_keeps_the_current_affiliation_until_it_starts(sessions: Sessions) -> None:
    env = Env(sessions, "D03", GOV_PERMS)

    def create(number: str, start: date, end: date | None) -> dict:
        return env.post(
            "/affiliations",
            {"record_kind": "AFFILIATION", "authority_name": "Board", "affiliation_number": number,
             "effective_from": iso(start), "valid_until": iso(end) if end else None, "change_reason": "Granted"},
            201,
        ).json()

    def activate(row: dict, status: int = 200):
        return env.post(f"/affiliations/{row['id']}/activate", {"expected_row_version": row["row_version"]}, status)

    def listed(**params) -> dict[int, str]:
        return {i["id"]: i["effective_status"] for i in env.get("/affiliations", **params)["items"]}

    current = create("A-1", PAST, FUTURE - timedelta(days=1))
    current = activate(current).json()
    renewal = env.post(
        f"/affiliations/{current['id']}/renew",
        {"expected_row_version": current["row_version"], "effective_from": iso(FUTURE),
         "valid_until": iso(FUTURE + timedelta(days=365)), "change_reason": "Renewal"},
    )
    assert renewal.status_code in (200, 201), renewal.text
    renewal = renewal.json()
    activate(renewal)
    states = listed()
    assert states[current["id"]] == "ACTIVE", states
    assert states[renewal["id"]] == "FUTURE", states
    assert current["id"] in listed(status="ACTIVE")
    # An overlapping second record of the same authority and number is still refused.
    other = create("A-1", PAST, None)
    activate(other, 409)
    # Once the renewal's first day is reached (arranged), the predecessor derives RENEWED.
    sup.sql(sessions, "UPDATE school_affiliation SET effective_from = :d WHERE id = :i", d=TODAY, i=renewal["id"])
    states = listed()
    assert states[current["id"]] == "RENEWED", states
    assert states[renewal["id"]] == "ACTIVE", states
    r = env.post(
        f"/affiliations/{current['id']}/retire",
        {"expected_row_version": listed_version(env, current["id"]), "change_reason": "Too late"},
    )
    assert r.status_code == 409, r.text


def listed_version(env: Env, affiliation_id: int) -> int:
    return next(i["row_version"] for i in env.get("/affiliations")["items"] if i["id"] == affiliation_id)


# ── F-12: a recorded assignment cannot be ended or cancelled in the past ─────────────────────


def test_f12_assignment_end_and_cancel_cannot_rewrite_the_past(sessions: Sessions) -> None:
    env = Env(sessions, "F12")
    old = sup.assign(sessions, env.tenant, 0, 0, iso(PAST))
    sup.sql(sessions, "UPDATE school_campus_assignment SET created_at = created_at - INTERVAL 40 DAY WHERE id = :i", i=old.id)
    url = f"{env.base}/campus-assignments/{old.id}"
    before = sup.sql(sessions, "SELECT starts_on, ends_on, status, row_version FROM school_campus_assignment WHERE id = :i", i=old.id)
    env.post(f"{url}/end", {"ends_on": iso(TODAY - timedelta(days=20)), "expected_row_version": old.row_version}, 409)
    r = env.post(f"{url}/cancel", {"expected_row_version": old.row_version})
    assert r.status_code == 409, r.text
    assert sup.sql(sessions, "SELECT starts_on, ends_on, status, row_version FROM school_campus_assignment WHERE id = :i", i=old.id) == before
    env.post(f"{url}/end", {"ends_on": iso(TODAY), "expected_row_version": old.row_version}, 200)


# ── D-04 / NR-08: numbering succession ───────────────────────────────────────────────────────


def test_d04_numbering_scheme_retirement_allows_a_successor(sessions: Sessions) -> None:
    env = Env(sessions, "D04")

    def scheme(code: str, start: date, prefix: str) -> dict:
        return env.post(
            "/numbering-schemes",
            {"scheme_code": code, "reference_type": "ADMISSION_NO", "prefix": prefix, "padding_width": 4,
             "start_number": 1, "format_pattern": "{PREFIX}{SEQ}", "reset_policy": "NEVER",
             "effective_from": iso(start)},
            201,
        ).json()

    def activate(row: dict, status: int = 200):
        return env.post(f"/numbering-schemes/{row['id']}/activate", {"expected_row_version": row["row_version"]}, status)

    first = scheme("ADM1", TODAY, "A-")
    first = activate(first).json()
    second = scheme("ADM2", FUTURE, "B-")
    activate(second, 409)
    ended = env.post(
        f"/numbering-schemes/{first['id']}/retire",
        {"expected_row_version": first["row_version"], "effective_to": iso(FUTURE)},
        200,
    ).json()
    assert ended["effective_to"] == iso(FUTURE) and ended["status"] == "ACTIVE", ended
    activate(second, 200)
    r = env.post(
        f"/numbering-schemes/{first['id']}/retire",
        {"expected_row_version": ended["row_version"], "effective_to": iso(TODAY - timedelta(days=1))},
    )
    assert r.status_code in (409, 422), r.text


# ── D-05: branding ───────────────────────────────────────────────────────────────────────────


def test_d05_retiring_a_future_branding_replacement_restores_the_predecessor(sessions: Sessions) -> None:
    env = Env(sessions, "D05b")

    def profile(name: str, start: date) -> dict:
        return env.post(
            "/branding-profiles",
            {"profile_name": name, "effective_from": iso(start), "change_reason": name},
            201,
        ).json()

    first = profile("One", TODAY)
    env.post(f"/branding-profiles/{first['id']}/activate", {"expected_row_version": first["row_version"]}, 200)
    second = profile("Two", FUTURE)
    second = env.post(
        f"/branding-profiles/{second['id']}/activate",
        {"expected_row_version": second["row_version"], "replace_active": True},
        200,
    ).json()
    assert _row(sessions, InstitutionalBrandingProfile, first["id"]).effective_to == FUTURE
    env.post(f"/branding-profiles/{second['id']}/retire", {"expected_row_version": second["row_version"]}, 200)
    predecessor = _row(sessions, InstitutionalBrandingProfile, first["id"])
    assert predecessor.status == "ACTIVE" and predecessor.effective_to is None


# ── D-06 / F-22: facility retirement ─────────────────────────────────────────────────────────


def _facility_setup(env: Env, code: str):
    campus = env.post("/campuses", {"campus_code": code, "name": code, "starts_on": iso(PAST)}, 201).json()
    facility_url = f"{env.org_url}/campuses/{campus['id']}/facilities"
    facility = env.post(
        facility_url,
        {"facility_code": f"{code}R", "name": "Room", "facility_type": "CLASSROOM", "physical_capacity": 40},
        201,
    ).json()
    cfg = env.config(f"CFG{code}", PAST, activate=False)
    return campus, facility, facility_url, cfg


def test_d06_ended_association_does_not_block_retirement(sessions: Sessions) -> None:
    env = Env(sessions, "D06")
    campus, facility, facility_url, cfg = _facility_setup(env, "D06")
    section = cfg["sections"][0]["id"]
    association = env.post(
        f"/academic-configs/{cfg['id']}/facility-associations",
        {"target_kind": "SECTION", "section_id": section, "campus_id": campus["id"], "facility_id": facility["id"],
         "effective_from": iso(PAST)},
        201,
    ).json()

    def retire(expected: int):
        r = env.cm.patch(
            f"{facility_url}/{facility['id']}",
            headers=env.hm,
            json={"expected_row_version": facility["row_version"], "status": "RETIRED"},
        )
        assert r.status_code == expected, r.text

    retire(409)
    env.post(
        f"/academic-configs/{cfg['id']}/facility-associations/{association['id']}/end",
        {"expected_row_version": association["row_version"], "effective_to": iso(TODAY)},
        200,
    )
    retire(200)
    history = env.get(f"/academic-configs/{cfg['id']}/facility-associations")
    assert any(i["id"] == association["id"] and i["effective_to"] == iso(TODAY) for i in history["items"])
    r = env.post(
        f"/academic-configs/{cfg['id']}/facility-associations",
        {"target_kind": "SECTION", "section_id": cfg["sections"][1]["id"], "campus_id": campus["id"],
         "facility_id": facility["id"], "effective_from": iso(TODAY)},
    )
    assert r.status_code == 409, r.text


# ── F-19 / F-20 / F-27: capacity history, approval lifecycle, configuration swap ─────────────


def _capacity_setup(env: Env, code: str):
    cfg = env.config(f"CFG{code}", PAST)
    year = env.year(f"Y{code}", PAST, TODAY + timedelta(days=200), cfg["id"])
    env.lifecycle(year["id"], "ACTIVATE")
    return cfg, year, cfg["classes"][0]["id"]


def _plan(env: Env, year: dict, cfg: dict, class_id: int, capacity: int, start: date) -> dict:
    return env.post(
        "/capacity-plans",
        {"academic_year_id": year["id"], "config_id": cfg["id"], "scope_level": "CLASS", "class_id": class_id,
         "planned_capacity": capacity, "effective_from": iso(start),
         "effective_to": year["ends_on"]},
        201,
    ).json()


def _capacity_on(env: Env, year: dict, class_id: int, on: date) -> int | None:
    return env.get("/capacity-resolution", academic_year_id=year["id"], class_id=class_id, as_of_date=iso(on))[
        "resolved_capacity"
    ]


def test_f19_revision_and_retirement_keep_capacity_history(sessions: Sessions) -> None:
    env = Env(sessions, "F19")
    cfg, year, class_id = _capacity_setup(env, "F19")
    first = _plan(env, year, cfg, class_id, 40, TODAY)
    first = env.post(f"/capacity-plans/{first['id']}/approve", {"expected_row_version": first["row_version"]}, 200).json()
    r = env.post(
        f"/capacity-plans/{first['id']}/revise",
        {"expected_row_version": first["row_version"], "planned_capacity": 45, "effective_from": iso(PAST)},
    )
    assert r.status_code in (409, 422), r.text
    revision = env.post(
        f"/capacity-plans/{first['id']}/revise",
        {"expected_row_version": first["row_version"], "planned_capacity": 50, "effective_from": iso(FUTURE)},
    )
    assert revision.status_code in (200, 201), revision.text
    revision = revision.json()
    revision = env.post(
        f"/capacity-plans/{revision['id']}/approve", {"expected_row_version": revision["row_version"]}, 200
    ).json()
    assert _capacity_on(env, year, class_id, TODAY) == 40
    assert _capacity_on(env, year, class_id, FUTURE - timedelta(days=1)) == 40
    assert _capacity_on(env, year, class_id, FUTURE) == 50
    # Withdrawing the not-yet-effective revision rewrites nothing that already applied.
    env.post(f"/capacity-plans/{revision['id']}/retire", {"expected_row_version": revision["row_version"]}, 200)
    assert _capacity_on(env, year, class_id, TODAY) == 40
    assert _row(sessions, AcademicCapacityPlan, revision["id"]).approved_capacity is None


def test_f27_year_configuration_cannot_be_swapped_under_capacity_plans(sessions: Sessions) -> None:
    env = Env(sessions, "F27")
    cfg = env.config("CFGF27", PAST)
    other = env.config("CFGF27B", PAST + timedelta(days=1), activate=False)
    year = env.year("YF27", PAST, TODAY + timedelta(days=200), cfg["id"])
    _plan(env, year, cfg, cfg["classes"][0]["id"], 30, TODAY)
    current = env.get(f"/academic-years/{year['id']}")
    for new_config in (other["id"], None):
        r = env.cm.patch(
            f"{env.base}/academic-years/{year['id']}",
            headers=env.hm,
            json={"expected_row_version": current["row_version"], "academic_config_id": new_config},
        )
        assert r.status_code == 409, r.text
    assert env.get(f"/academic-years/{year['id']}")["academic_config_id"] == cfg["id"]


def test_f15_f17_f18_f20_governed_capacity_approval(sessions: Sessions) -> None:
    env = Env(sessions, "F20")
    cfg, year, class_id = _capacity_setup(env, "F20")
    rule = env.post(
        f"{env.org_url}/approval-policy-rules",
        {"scope_type": "SCHOOL", "school_id": env.s1.id, "rule_code": "CAPACITY_GATE", "target_kind": "CAPACITY_PLAN",
         "action_code": "APPROVE", "create_permission": "academic.manage",
         "approve_permission": "academic_capacity.approve", "effective_from": iso(TODAY), "change_reason": "Gate"},
        201,
        client=env.admin,
        headers=env.ha,
    ).json()
    env.post(
        f"{env.org_url}/approval-policy-rules/{rule['id']}/activate",
        {"expected_row_version": rule["row_version"]},
        200,
        client=env.admin,
        headers=env.ha,
    )
    _checker, ck, hk = _actor(sessions, env.tenant, "f20_checker", SCHOOL_PERMS, env.s1)
    _plain, pl, hp = _actor(sessions, env.tenant, "f20_plain", ("school.view", "academic.view", "academic.manage"), env.s1)

    plan = _plan(env, year, cfg, class_id, 35, TODAY)
    url = f"/capacity-plans/{plan['id']}"
    env.post(f"{url}/approve", {"expected_row_version": plan["row_version"]}, 409)
    plan = env.post(f"{url}/submit", {"expected_row_version": plan["row_version"]}, 200).json()
    request_id = plan["approval_request_id"]
    assert request_id is not None

    # F-18: without the protected permission an existing and a missing plan look the same.
    for target in (plan["id"], 999999):
        r = pl.post(f"{env.base}/capacity-plans/{target}/approve", headers=hp, json={"expected_row_version": 1})
        assert r.status_code == 403, r.text
    # F-15: the requester cannot finalize.
    env.post(f"{url}/approve", {"expected_row_version": plan["row_version"]}, 409)
    decision = ck.post(f"{env.org_url}/approvals/{request_id}/approve", headers=hk, json={"remarks": "ok"})
    assert decision.status_code == 200, decision.text
    env.post(f"{url}/approve", {"expected_row_version": plan["row_version"]}, 403)

    # F-17: an approval whose validity lapsed cannot be executed.
    expiry = _row(sessions, ApprovalRequest, request_id).expires_at
    sup.sql(sessions, "UPDATE approval_request SET expires_at = UTC_TIMESTAMP(6) - INTERVAL 1 HOUR WHERE id = :i", i=request_id)
    r = ck.post(f"{env.base}{url}/approve", headers=hk, json={"expected_row_version": plan["row_version"]})
    assert r.status_code == 409, r.text
    sup.sql(sessions, "UPDATE approval_request SET expires_at = :e WHERE id = :i", e=expiry, i=request_id)
    done = ck.post(f"{env.base}{url}/approve", headers=hk, json={"expected_row_version": plan["row_version"]})
    assert done.status_code == 200, done.text

    request = _row(sessions, ApprovalRequest, request_id)
    assert request.status == "APPROVED" and request.executed_at is not None
    with sessions() as db:
        actions = list(
            db.scalars(select(ApprovalDecision.decision).where(ApprovalDecision.approval_request_id == request_id))
        )
    assert "EXECUTED" in actions, actions

    # A rejected plan and a retired plan leave no request looking actionable.
    second = _plan(env, year, cfg, cfg["classes"][1]["id"], 20, TODAY)
    second = env.post(f"/capacity-plans/{second['id']}/submit", {"expected_row_version": second["row_version"]}, 200).json()
    r = ck.post(f"{env.base}/capacity-plans/{second['id']}/reject", headers=hk,
                json={"expected_row_version": second["row_version"], "remarks": "no"})
    assert r.status_code == 200, r.text
    assert _row(sessions, ApprovalRequest, second["approval_request_id"]).status == "REJECTED"
    third = _plan(env, year, cfg, cfg["classes"][2]["id"], 20, TODAY)
    third = env.post(f"/capacity-plans/{third['id']}/submit", {"expected_row_version": third["row_version"]}, 200).json()
    env.post(f"/capacity-plans/{third['id']}/retire", {"expected_row_version": third["row_version"]}, 200)
    assert _row(sessions, ApprovalRequest, third["approval_request_id"]).status == "CANCELLED"


# ── D-07 / F-41 / F-28: bulk master data ─────────────────────────────────────────────────────


def _bulk(env: Env, verb: str, entity: str, csv_text: str, key: str | None = None):
    data = {"entity_type": entity}
    if key is not None:
        data["idempotency_key"] = key
    return env.cm.post(
        f"{env.base}/bulk-master-data/import/{verb}",
        headers=env.hm,
        data=data,
        files={"file": ("rows.csv", csv_text.encode("utf-8"), "text/csv")},
    )


def test_d07_f28_f41_bulk_parity_and_export_names(sessions: Sessions) -> None:
    env = Env(sessions, "D07")
    cfg = env.config("CFGD07", PAST, activate=False)
    r = _bulk(env, "execute", "ACADEMIC_LEVEL",
              f"config_code,level_code,name,display_order\n{cfg['config_code']},ZERO,Zero,0\n"
              f"{cfg['config_code']},BLANK,Blank,\n{cfg['config_code']},SEVEN,Seven,7\n", "d07-levels")
    assert r.status_code == 201, r.text
    levels = {i["level_code"]: i["display_order"] for i in env.get(f"/academic-configs/{cfg['id']}")["levels"]}
    assert (levels["ZERO"], levels["BLANK"], levels["SEVEN"]) == (0, 1, 7)
    negative = _bulk(env, "preview", "ACADEMIC_LEVEL",
                     f"config_code,level_code,name,display_order\n{cfg['config_code']},NEG,Neg,-1\n")
    assert negative.json()["error_count"] == 1, negative.text

    # F-28: full-width and padded spellings are one code, in preview as in execution.
    lookalike = "department_code,name\nsci,Science\nＳＣＩ,Science again\n"
    preview = _bulk(env, "preview", "ACADEMIC_DEPARTMENT", lookalike).json()
    assert preview["error_count"] == 1 and preview["can_execute"] is False, preview
    good = "department_code,name\n  arts   dept ,Arts\n"
    assert _bulk(env, "execute", "ACADEMIC_DEPARTMENT", good, "f28-good").status_code == 201
    with sessions() as db:
        codes = list(db.scalars(select(AcademicDepartment.department_code).where(AcademicDepartment.organization_id == env.org_id)))
    assert "arts dept" in codes and len(codes) == len({c.upper() for c in codes}), codes
    again = _bulk(env, "preview", "ACADEMIC_DEPARTMENT", "department_code,name\nARTS DEPT,Arts\n").json()
    assert again["duplicate_count"] == 1, again

    export = env.cm.get(f"{env.base}/bulk-master-data/export/academic_department", headers=env.hm)
    assert export.status_code == 200, export.text
    assert export.headers["content-disposition"] == 'attachment; filename="academic_department_export.csv"'
    bad = env.cm.get(f"{env.base}/bulk-master-data/export/nope%22;x", headers=env.hm)
    assert bad.status_code in (404, 422) and "nope" not in bad.text, bad.text


# ── F-31 / F-32: curriculum lineage and reactivation ─────────────────────────────────────────


def test_f31_f32_curriculum_lineage_and_retired_record_reactivation(sessions: Sessions) -> None:
    env = Env(sessions, "F31")
    cfg = env.config("CFGF31", PAST, activate=False)
    subject = env.post("/subjects", {"subject_code": "PHY", "name": "Physics", "category": "CORE"}, 201).json()
    offerings = f"/academic-configs/{cfg['id']}/curriculum-offerings"
    level_of = {c["id"]: c["level_id"] for c in cfg["classes"]}
    first_class = cfg["classes"][0]["id"]
    foreign_level = next(lv["id"] for lv in cfg["levels"] if lv["id"] != level_of[first_class])
    r = env.post(offerings, {"subject_id": subject["id"], "class_id": first_class, "level_id": foreign_level})
    assert r.status_code in (409, 422), r.text
    section = next(s for s in cfg["sections"] if level_of.get(s["class_id"]) is not None)
    r = env.post(offerings, {"subject_id": subject["id"], "section_id": section["id"], "level_id": foreign_level
                             if level_of[section["class_id"]] != foreign_level else level_of[first_class]})
    assert r.status_code in (409, 422), r.text
    offering = env.post(offerings, {"subject_id": subject["id"], "class_id": first_class}, 201).json()
    env.post(f"{offerings}/{offering['id']}/retire", {"expected_row_version": offering["row_version"]}, 200)
    revived = env.post(offerings, {"subject_id": subject["id"], "class_id": first_class, "offering_type": "ELECTIVE"}, 201).json()
    assert revived["id"] == offering["id"] and revived["status"] == "ACTIVE" and revived["offering_type"] == "ELECTIVE"


# ── F-35 / F-36: evidence ────────────────────────────────────────────────────────────────────


def test_f35_suspended_member_is_not_readiness_evidence(sessions: Sessions) -> None:
    env = Env(sessions, "F35")

    def staff_check() -> str:
        items = env.get("/readiness")["rules"]
        return next(i["evidence_summary"] for i in items if "School-level role" in i["evidence_summary"])

    _actor(sessions, env.tenant, "f35_second", ("school.view",), env.s1)
    assert staff_check().startswith("2 member"), staff_check()
    person_id = sup.sql(sessions, "SELECT id FROM organization_membership WHERE organization_id = :o ORDER BY id DESC LIMIT 1", o=env.org_id)[0][0]
    sup.sql(sessions, "UPDATE organization_membership SET membership_status = 'SUSPENDED' WHERE id = :i", i=person_id)
    assert staff_check().startswith("Only one member"), staff_check()


@pytest.fixture
def isolated_storage(tmp_path):
    configure_storage_backend(LocalTempStorageBackend(tmp_path / "store"))
    configure_malware_scanner(None)
    try:
        yield tmp_path / "store"
    finally:
        configure_storage_backend(None)
        configure_malware_scanner(None)


def test_f36_document_link_and_retirement_cannot_both_commit(sessions: Sessions, isolated_storage) -> None:
    env = Env(sessions, "F36", GOV_PERMS)
    affiliation = env.post(
        "/affiliations",
        {"record_kind": "AFFILIATION", "authority_name": "Board", "affiliation_number": "F36",
         "effective_from": iso(TODAY), "change_reason": "Granted"},
        201,
    ).json()
    uploaded = env.cm.post(
        f"{env.base}/documents",
        headers=env.hm,
        data={"category": "AFFILIATION_EVIDENCE", "title": "Certificate"},
        files={"file": ("c.pdf", PDF_BYTES, "application/pdf")},
    )
    assert uploaded.status_code == 201, uploaded.text
    document = uploaded.json()["document"]
    barrier = threading.Barrier(2)

    def link():
        barrier.wait(5)
        return env.post(f"/affiliations/{affiliation['id']}/documents", {"document_id": document["id"]})

    def retire():
        barrier.wait(5)
        return env.post(f"/documents/{document['id']}/retire",
                        {"expected_row_version": document["row_version"], "change_reason": "Withdrawn"})

    with ThreadPoolExecutor(2) as pool:
        linking, retiring = pool.submit(link), pool.submit(retire)
        linked, retired = linking.result(), retiring.result()
    with sessions() as db:
        links = db.scalar(select(func.count(InstitutionalDocumentLink.id)).where(InstitutionalDocumentLink.document_id == document["id"]))
    state = _row(sessions, InstitutionalDocument, document["id"]).status
    assert retired.status_code in (200, 409), retired.text
    assert links == (1 if linked.status_code == 201 else 0), (linked.text, links)
    # After retirement nothing further links.
    if state == "RETIRED":
        assert env.post(f"/affiliations/{affiliation['id']}/documents", {"document_id": document["id"]}).status_code == 409


# ── F-49 / F-33: a concurrent revocation is ordered with the write ───────────────────────────


def test_f49_revoked_actor_cannot_write_after_the_revocation_commits(sessions: Sessions) -> None:
    env = Env(sessions, "F49")
    migrator = sessions.kw["info"]["migrator"]


    outcome: dict[str, object] = {}
    with migrator() as holder, holder.begin():
        # Hold the organization exclusively, as a revocation does, and revoke inside it.
        holder.execute(text("SELECT id FROM organization WHERE id = :o FOR UPDATE"), {"o": env.org_id})
        holder.execute(
            text("UPDATE role_assignment SET status = 'REVOKED' WHERE membership_id = :m"),
            {"m": env.mgr.membership.id},
        )

        def write() -> None:
            outcome["response"] = env.post("/teaching-mediums", {"medium_code": "F49", "name": "Blocked"})

        worker = sup.start(write)
        worker.join(2)
        outcome["blocked_while_locked"] = worker.is_alive()
    worker.join(30)
    response = outcome["response"]
    assert outcome["blocked_while_locked"] is True
    assert response.status_code in (401, 403, 409), response.text
    assert sup.sql(sessions, "SELECT COUNT(*) FROM teaching_medium WHERE organization_id = :o", o=env.org_id)[0][0] == 0


def test_f33_wrong_actors_cannot_change_new_module_records(sessions: Sessions) -> None:
    env = Env(sessions, "F33")
    scheme = env.post(
        "/numbering-schemes",
        {"scheme_code": "F33", "reference_type": "CUSTOM", "padding_width": 3, "start_number": 1,
         "format_pattern": "{SEQ}", "reset_policy": "NEVER", "effective_from": iso(TODAY)},
        201,
    ).json()
    before = sup.sql(sessions, "SELECT status, row_version FROM numbering_scheme WHERE id = :i", i=scheme["id"])
    body = {"expected_row_version": scheme["row_version"]}
    path = f"{env.base}/numbering-schemes/{scheme['id']}"

    _viewer, cv, hv = _actor(sessions, env.tenant, "f33_view", ("school.view", "numbering.view"), env.s1)
    _sibling, cs, hs = _actor(sessions, env.tenant, "f33_s2", SCHOOL_PERMS, env.s2)
    other = sup.make_tenant(sessions, "F33Other")
    co = _client(sessions, other.admin.user_id, "f33-other")
    ho = _ws(co, other.organization.id)
    for action in ("activate", "retire"):
        assert cv.post(f"{path}/{action}", headers=hv, json=body).status_code == 403
        assert cs.post(f"{path}/{action}", headers=hs, json=body).status_code == 403
        assert co.post(f"{path}/{action}", headers=ho, json=body).status_code in (403, 404)
        r = cs.post(f"{env.org_url}/schools/{env.s2.id}/numbering-schemes/{scheme['id']}/{action}", headers=hs, json=body)
        assert r.status_code == 404, r.text
    assert sup.sql(sessions, "SELECT status, row_version FROM numbering_scheme WHERE id = :i", i=scheme["id"]) == before


# ── F-44: a real MariaDB transient conflict rolls back and retries ───────────────────────────


def test_f44_real_snapshot_conflict_is_classified_rolled_back_and_retried(sessions: Sessions) -> None:
    """No simulated error: a second connection commits between this transaction's read and its
    locking read, and MariaDB itself raises 1020 (innodb_snapshot_isolation)."""
    env = Env(sessions, "F44")
    migrator = sessions.kw["info"]["migrator"]
    attempts: list[int] = []

    with sessions() as session:

        def operation() -> str:
            attempts.append(len(attempts) + 1)
            session.execute(text("UPDATE campus SET name = CONCAT(name, '+') WHERE id = :i"),
                            {"i": env.tenant.campuses[1].id})
            session.execute(text("SELECT name FROM campus WHERE id = :i"), {"i": env.tenant.campuses[0].id}).scalar_one()
            if len(attempts) == 1:
                with migrator() as other, other.begin():
                    other.execute(text("UPDATE campus SET name = 'Changed elsewhere' WHERE id = :i"),
                                  {"i": env.tenant.campuses[0].id})
            return session.execute(
                text("SELECT name FROM campus WHERE id = :i FOR UPDATE"), {"i": env.tenant.campuses[0].id}
            ).scalar_one()

        before = sup.sql(sessions, "SELECT name FROM campus WHERE id = :i", i=env.tenant.campuses[1].id)[0][0]
        assert run_with_transient_retry(session, operation) == "Changed elsewhere"

    assert attempts == [1, 2]
    after = sup.sql(sessions, "SELECT name FROM campus WHERE id = :i", i=env.tenant.campuses[1].id)[0][0]
    assert after == before + "+", "the failed attempt's write must have been rolled back"


# ── F-23: multipart upload limits ────────────────────────────────────────────────────────────


def test_f23_multipart_upload_limits(sessions: Sessions, isolated_storage) -> None:
    env = Env(sessions, "F23", GOV_PERMS)
    url = f"{env.base}/documents"
    data = {"category": "AFFILIATION_EVIDENCE", "title": "Certificate"}
    ok = env.cm.post(url, headers=env.hm, data=data, files={"file": ("c.pdf", PDF_BYTES, "application/pdf")})
    assert ok.status_code == 201, ok.text
    huge = b"%PDF-1.7\n" + b"0" * (7 * 1024 * 1024)

    def count() -> int:
        return sup.sql(sessions, "SELECT COUNT(*) FROM institutional_document WHERE organization_id = :o", o=env.org_id)[0][0]

    declared = env.cm.post(url, headers=env.hm, data=data, files={"file": ("big.pdf", huge, "application/pdf")})
    assert declared.status_code == 413, declared.text

    boundary = "x-boundary"
    head = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"category\"\r\n\r\nAFFILIATION_EVIDENCE\r\n"
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"title\"\r\n\r\nStreamed\r\n"
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"s.pdf\"\r\n"
            "Content-Type: application/pdf\r\n\r\n").encode()

    def chunks():
        yield head
        for offset in range(0, len(huge), 65536):
            yield huge[offset : offset + 65536]
        yield f"\r\n--{boundary}--\r\n".encode()

    streamed = env.cm.post(
        url, headers={**env.hm, "Content-Type": f"multipart/form-data; boundary={boundary}"}, content=chunks()
    )
    assert "content-length" not in streamed.request.headers
    assert streamed.status_code == 413, streamed.text

    anonymous = _client_for(sessions).post(url, data=data, files={"file": ("c.pdf", PDF_BYTES, "application/pdf")})
    assert anonymous.status_code in (401, 403), anonymous.text
    assert count() == 1
    assert len([p for p in isolated_storage.rglob("*") if p.is_file()]) == 1


# ── F-14 / F-38: preview and execution agree about retired masters ───────────────────────────


def test_f14_f38_rollover_preview_and_execution_agree_on_retired_masters(sessions: Sessions) -> None:
    env = Env(sessions, "F38")
    cfg = env.config("CFGF38", PAST, activate=False)
    year = env.year("YF38", PAST, TODAY + timedelta(days=100), cfg["id"])
    kept = env.post("/subjects", {"subject_code": "MAT", "name": "Maths", "category": "CORE"}, 201).json()
    dropped = env.post("/subjects", {"subject_code": "OLD", "name": "Old", "category": "CORE"}, 201).json()
    offerings = f"/academic-configs/{cfg['id']}/curriculum-offerings"
    for subject in (kept, dropped):
        env.post(offerings, {"subject_id": subject["id"], "class_id": cfg["classes"][0]["id"]}, 201)
    retired = env.cm.patch(
        f"{env.base}/subjects/{dropped['id']}",
        headers=env.hm,
        json={"expected_row_version": dropped["row_version"], "status": "RETIRED"},
    )
    assert retired.status_code == 200, retired.text

    request = {
        "source_academic_year_id": year["id"],
        "source_config_id": cfg["id"],
        "destination_year_code": "YF38N",
        "destination_year_name": "Next",
        "destination_starts_on": iso(TODAY + timedelta(days=101)),
        "destination_ends_on": iso(TODAY + timedelta(days=400)),
        "destination_config_code": "CFGF38N",
        "destination_config_name": "Next",
        "selected_categories": ["CONFIG_HIERARCHY", "CURRICULUM_OFFERINGS"],
    }
    preview = env.post("/academic-rollovers/preview", request, 200).json()
    assert preview["eligible_counts"]["curriculum_offerings"] == 1, preview
    assert any(w["code"] == "RETIRED_MASTERS_NOT_COPIED" for w in preview["warnings"]), preview["warnings"]
    assert sup.sql(sessions, "SELECT COUNT(*) FROM school_academic_config WHERE organization_id = :o", o=env.org_id)[0][0] == 1

    run = env.post("/academic-rollovers", {**request, "idempotency_key": "f38"}, 201).json()
    copied = sup.sql(
        sessions,
        "SELECT subject_id FROM curriculum_offering WHERE config_id = :c",
        c=run["destination_config_id"],
    )
    assert [r[0] for r in copied] == [kept["id"]]
    replay = env.post("/academic-rollovers", {**request, "idempotency_key": "f38"}, 201).json()
    assert replay["destination_config_id"] == run["destination_config_id"]
