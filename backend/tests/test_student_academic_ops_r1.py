"""STU-IMPL-005-R1: acceptance reconciliation. Retired capacity plans, explicitly mandatory subject sets,
mandatory configured prerequisites versus unconfigured policy, and exceptions. Synthetic data."""

from __future__ import annotations

import pytest

from tests.test_student_academic_ops import A, _cap, _codes
from tests.test_student_enrollment import _day, _sql
from tests.org_support import Sessions

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]


def test_a_retired_capacity_plan_governs_only_the_days_it_governed(sessions: Sessions) -> None:
    """R1-AC-04, R1-AC-05: SCH-026 retirement end-dates an approved plan to yesterday, so the days it
    governed stay governed (history), and days after it are no longer constrained by it."""
    w = A(sessions)
    w.plan(w.y1, section=w.sections["9A"], capacity=1)
    a, b, c = (w.student(n) for n in ("Aarav Patel", "Bhavya Shah", "Chitra Rao"))
    place = {"class_id": w.c9, "section_id": w.sections["9A"]}
    assert w.enroll(a, started_on=_day(-100), placement=place).status_code == 201
    plan_id, version = _sql(w, "SELECT id, row_version FROM academic_capacity_plan")[0]
    retired = w.ok("post", f"/capacity-plans/{plan_id}/retire", json={"expected_row_version": version}, status=200)
    assert retired["status"] == "RETIRED" and retired["approved_capacity"] == 1  # the figure survives for history
    assert retired["effective_to"] == _day(-1)  # SCH-026: end-dated to yesterday
    # A day the plan governed is still evaluated against it, and the seat is still taken.
    assert _cap(w.enroll(b, started_on=_day(-100), placement=place))
    report = w.client("ops").get(w.url(suffix=f"/academic-years/{w.y1}/student-capacity?class_id={w.c9}&section_id={w.sections['9A']}&as_of={_day(-50)}"))
    assert report.status_code == 200 and report.json()["lines"][0]["enforced"] and report.json()["lines"][0]["occupied"] == 1
    # From today on nothing governs the section: SCH-026 gives a retired plan no authority over new days.
    today = w.client("ops").get(w.url(suffix=f"/academic-years/{w.y1}/student-capacity?class_id={w.c9}&section_id={w.sections['9A']}")).json()
    assert today["lines"] == []
    assert w.enroll(c, started_on=_day(0), placement=place).status_code == 201
    # The earlier enrollment and its history are untouched.
    assert _sql(w, "SELECT COUNT(*) FROM student_enrollment WHERE status = 'ACTIVE'")[0][0] == 2


def test_an_explicitly_mandatory_subject_set_is_required_but_nothing_else_is_invented(sessions: Sessions) -> None:
    """R1-AC-01, R1-AC-02, R1-AC-06, R1-AC-07."""
    w = A(sessions)
    maths, science, games, drama = (w.subject(c, n) for c, n in (("MATH", "Mathematics"), ("SCI", "Science"), ("GAM", "Games"), ("DRA", "Drama")))
    o_maths, o_sci = w.offering(maths, klass=w.c9), w.offering(science, klass=w.c9)
    o_games = w.offering(games, klass=w.c9)  # MANDATORY by default, outside any set: not explicitly required
    o_drama = w.offering(drama, klass=w.c9, kind="ELECTIVE")
    group = w.ok("post", f"/academic-configs/{w.cfg}/subject-groups",
                 json={"group_code": "CORE", "name": "Core", "group_kind": "MANDATORY_SET", "class_id": w.c9, "min_select": 1, "max_select": 1})
    for off in (o_maths, o_sci):
        w.ok("post", f"/academic-configs/{w.cfg}/subject-groups/{group['id']}/items", json={"offering_id": off})
    w.org_year_active(w.y2)
    sid = w.student()
    plan = w.planned(sid, placement={"class_id": w.c9, "section_id": w.sections["9A"]}).json()
    base = f"/students/{sid}/enrollments/{plan['id']}"
    add = lambda off: w.client("ops").post(w.url(suffix=f"{base}/subjects"), json={"offering_id": off})  # noqa: E731
    blocked = w.activate(sid, plan["id"], plan["row_version"])
    assert _codes(blocked) == (409, "ELIGIBILITY_BLOCKED") and "MANDATORY_SET_INCOMPLETE" in blocked.json()["message"]
    assert add(o_maths).status_code == 201
    assert "MANDATORY_SET_INCOMPLETE" in w.activate(sid, plan["id"], plan["row_version"]).json()["message"]
    assert add(o_sci).status_code == 201  # a mandatory set is not capped by max_select
    state = w.client("ops").get(w.url(suffix=f"{base}/available-subjects")).json()
    assert state["groups"][0]["required"] == 2 and state["groups"][0]["selected"] == 2
    # Unspecified combinations and the unselected standalone mandatory offering are not invented as rules.
    assert add(o_drama).status_code == 201
    assert "STANDALONE_MANDATORY_OFFERING_COMPULSION_NOT_CONFIGURED" in state["unresolved_policy"]
    ok = w.activate(sid, plan["id"], plan["row_version"])
    assert ok.status_code == 200, ok.text
    assert o_games not in {x["offering_id"] for x in w.client("ops").get(w.url(suffix=f"{base}/subjects")).json()["items"]}


def test_configured_mandatory_prerequisites_block_unconfigured_policy_does_not(sessions: Sessions) -> None:
    """R1-AC-01, R1-AC-02, R1-AC-03."""
    w = A(sessions)
    w.org_year_active(w.y2)
    with_rule, without = w.student("Aarav Patel"), w.student("Bhavya Shah")
    p1 = w.planned(with_rule, placement={"class_id": w.c9}).json()
    p2 = w.planned(without, placement={"class_id": w.c9}).json()
    # Nothing configured: reported as NOT_CONFIGURED, no restriction invented, activation allowed.
    first = w.client("ops").get(w.url(suffix=f"/students/{without}/enrollments/{p2['id']}/eligibility")).json()
    assert first["disposition"] == "PASS" and "SCHOOL_ELIGIBILITY_RULES" in first["unverified"]
    assert w.activate(without, p2["id"], p2["row_version"]).status_code == 200
    # The school configures a required document: now a missing one fails and blocks (it is not "not configured").
    rule = w.rule(rule_code="DOC-1", name="Birth proof", rule_type="DOCUMENT_VERIFIED", document_category="OTHER",
                  min_verification="INTERNALLY_REVIEWED", allows_exception=True).json()
    blocked = w.activate(with_rule, p1["id"], p1["row_version"])
    assert _codes(blocked) == (409, "ELIGIBILITY_BLOCKED") and "DOCUMENT_MISSING" in blocked.json()["message"]
    # Only a specific, permitted, justified exception releases it, and only that rule.
    ex_url = w.url(suffix=f"/students/{with_rule}/enrollments/{p1['id']}/eligibility-exceptions")
    assert w.client("ops").post(ex_url, json={"rule_id": rule["id"], "reason": "Documents follow"}).status_code == 403
    assert w.client("excp").post(ex_url, json={"rule_id": rule["id"], "reason": "Documents follow"}).status_code == 201
    assert w.activate(with_rule, p1["id"], p1["row_version"]).status_code == 200
    snap = _sql(w, "SELECT eligibility_snapshot_json FROM student_enrollment WHERE id = :e", e=p1["id"])[0][0]
    assert '"WAIVED"' in snap and "DOC-1" in snap
