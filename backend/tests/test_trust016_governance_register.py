"""TRUST-016: Trustees & Governing Body Register (Database and Backend).

Covers governing bodies, reusable member profiles, effective-dated appointments and their lifecycle,
representatives, the as-of register, retirement rules, Trust-level authorization and isolation,
concurrency, audit evidence and the database guards.
"""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from app.audit.models import AuditEvent
from app.authz.models import RoleAssignment
from app.governance.models import InstitutionalAppointment, InstitutionalBody
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_residual_002_governance_documents import _client, _ws
from tests.test_residual_003_remediation import iso
from tests.business_date import business_today

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]

TODAY = business_today()
VIEW, MANAGE = "trust_governance.view", "trust_governance.manage"


def days(n: int) -> str:
    return iso(TODAY + timedelta(days=n))


class Reg:
    def __init__(self, sessions: Sessions, label: str) -> None:
        self.sessions = sessions
        self.tenant = sup.make_tenant(sessions, label)
        self.org_id = self.tenant.organization.id
        self.s1 = self.tenant.schools[0]
        self.url = f"/api/v1/organizations/{self.org_id}/governance-register"
        self.admin = _client(sessions, self.tenant.admin.user_id, f"{label}-admin")
        self.ha = _ws(self.admin, self.org_id)
        self.label = label

    def actor(self, name: str, perms, school=None):
        person = sup.make_person(self.sessions, self.tenant, f"{self.label}_{name}".lower())
        role = sup.make_role(self.sessions, self.tenant, f"{self.label}_{name}_r".lower(), perms)
        sup.give(self.sessions, self.tenant.context, person, role, school)
        client = _client(self.sessions, person.user_id, f"{self.label}-{name}")
        return client, _ws(client, self.org_id, school.id if school else None)

    def call(self, method, path, body=None, status=None, client=None, headers=None, params=None):
        r = (client or self.admin).request(
            method, f"{self.url}{path}", headers=headers or self.ha, json=body, params=params
        )
        if status is not None:
            assert r.status_code == status, f"{method} {path}: {r.status_code} {r.text}"
        return r

    def get(self, path, status=200, **kw):
        r = self.call("GET", path, status=status, **kw)
        return r.json() if status < 300 else r

    def body(self, code="BOT", status=201, **extra):
        payload = {"body_code": code, "name": "Board of Trustees", "body_type": "BOARD_OF_TRUSTEES"} | extra
        r = self.call("POST", "/bodies", payload, status)
        return r.json() if status < 300 else r

    def member(self, name="Asha Verma", status=201, **extra):
        r = self.call("POST", "/members", {"full_name": name} | extra, status)
        return r.json() if status < 300 else r

    def appoint(self, body, member, status=201, **extra):
        payload = {
            "body_id": body["id"],
            "person_id": member["id"],
            "designation": "Trustee",
            "effective_from": days(-100),
        } | extra
        r = self.call("POST", "/appointments", payload, status)
        return r.json() if status < 300 else r

    def end(self, appt, kind="RESIGNED", date_=None, status=200, client=None, headers=None, **extra):
        payload = {
            "expected_row_version": appt["row_version"],
            "cessation_kind": kind,
            "cessation_date": date_ or days(-1),
            "reason": "Personal reasons",
        } | extra
        r = self.call("POST", f"/appointments/{appt['id']}/end", payload, status, client=client, headers=headers)
        return r.json() if status < 300 else r


# ── AC-01 / AC-02: governing bodies ──────────────────────────────────────────────────────────


def test_bodies_are_created_read_updated_and_unique_within_the_trust(sessions: Sessions) -> None:
    t = Reg(sessions, "T16A")
    body = t.body("bot", description="Trust board", established_on=days(-3000))
    assert body["body_code"] == "BOT" and body["status"] == "ACTIVE" and body["established_on"] == days(-3000)
    assert t.get(f"/bodies/{body['id']}")["name"] == "Board of Trustees"
    assert [b["id"] for b in t.get("/bodies")["items"]] == [body["id"]]

    assert t.body("BoT", status=409).status_code == 409  # case-insensitive duplicate in the same Trust
    t.body("BAD", body_type="NOT_A_TYPE", status=422)
    t.call("POST", "/bodies", {"body_code": "X", "name": "  ", "body_type": "CUSTOM"}, 422)
    t.call("POST", "/bodies", {"body_code": "X", "name": "N", "body_type": "CUSTOM", "extra": 1}, 422)

    updated = t.call(
        "PATCH", f"/bodies/{body['id']}",
        {"expected_row_version": body["row_version"], "name": "Board of Trustees (Main)", "description": None}, 200,
    ).json()
    assert updated["name"] == "Board of Trustees (Main)" and updated["description"] is None
    assert updated["row_version"] == body["row_version"] + 1 and updated["body_code"] == "BOT"
    t.call("PATCH", f"/bodies/{body['id']}", {"expected_row_version": body["row_version"], "name": "Stale"}, 409)
    t.call("PATCH", f"/bodies/{body['id']}", {"expected_row_version": updated["row_version"], "body_code": "NEW"}, 422)
    t.call("PATCH", f"/bodies/{body['id']}", {"expected_row_version": updated["row_version"]}, 422)  # nothing to change

    other = Reg(sessions, "T16A2")  # the same code is free in another Trust; nothing is shared
    assert other.body("BOT")["id"] != body["id"]
    assert [b["name"] for b in other.get("/bodies")["items"]] == ["Board of Trustees"]
    # A Trust may hold several bodies or none; nothing is created automatically.
    assert Reg(sessions, "T16A3").get("/bodies")["items"] == []


# ── AC-03: reusable members, no account needed ───────────────────────────────────────────────


def test_member_profiles_are_reusable_and_need_no_account(sessions: Sessions) -> None:
    t = Reg(sessions, "T16B")
    with sessions() as db:
        accounts_before = db.scalar(text("SELECT COUNT(*) FROM user_account"))
        assignments_before = db.scalar(select(func.count()).select_from(RoleAssignment))
    asha = t.member(contact_email="asha@example.org", contact_phone="+91 98000 00000", occupation="Retired headmistress",
                    correspondence_address="4 Lake View, Pune")
    assert asha["person_type"] == "EXTERNAL_PERSON" and asha["membership_id"] is None and asha["occupation"]
    board, finance = t.body("BOT"), t.body("FIN", name="Finance Committee", body_type="FINANCE_COMMITTEE")
    first = t.appoint(board, asha)
    second = t.appoint(finance, asha, designation="Treasurer")  # one profile, several bodies
    third = t.appoint(board, asha, designation="Secretary")  # and several designations in one body
    assert {first["person_id"], second["person_id"], third["person_id"]} == {asha["id"]}
    assert len(t.get("/appointments", params={"person_id": asha["id"]})["items"]) == 3

    updated = t.call("PATCH", f"/members/{asha['id']}", {"expected_row_version": asha["row_version"], "occupation": "Educationist"}, 200).json()
    assert updated["occupation"] == "Educationist" and updated["contact_email"] == "asha@example.org"
    t.call("PATCH", f"/members/{asha['id']}", {"expected_row_version": asha["row_version"], "occupation": "Stale"}, 409)
    # A profile with open appointments cannot be deactivated; an unused one can.
    t.call("PATCH", f"/members/{asha['id']}", {"expected_row_version": updated["row_version"], "status": "INACTIVE"}, 409)
    spare = t.member("Rohan Iyer")
    gone = t.call("PATCH", f"/members/{spare['id']}", {"expected_row_version": spare["row_version"], "status": "INACTIVE"}, 200).json()
    assert gone["status"] == "INACTIVE"
    t.appoint(board, spare, status=422)  # an inactive profile cannot be appointed
    assert [m["full_name"] for m in t.get("/members", params={"status": "ACTIVE"})["items"]] == ["Asha Verma"]
    t.call("POST", "/members", {"full_name": "X", "aadhaar": "1234"}, 422)  # no sensitive identifiers are accepted
    with sessions() as db:
        assert db.scalar(text("SELECT COUNT(*) FROM user_account")) == accounts_before
        assert db.scalar(select(func.count()).select_from(RoleAssignment)) == assignments_before


# ── AC-04 / AC-05 / AC-06: appointments, overlap, current/future/expired ─────────────────────


def test_appointments_resolve_by_date_and_overlapping_duplicates_are_refused(sessions: Sessions) -> None:
    t = Reg(sessions, "T16C")
    board, member = t.body("BOT"), t.member()
    current = t.appoint(board, member, designation="  Managing   Trustee ", appointment_reference="Resolution 4/2024",
                        notes="Elected at the annual meeting", effective_to=days(400))
    assert current["designation"] == "Managing Trustee" and current["tenure_state"] == "CURRENT"
    assert current["planned_effective_to"] == days(400) and current["appointed_on"] == days(-100)
    assert current["appointment_reference"] == "Resolution 4/2024" and current["status"] == "ACTIVE"

    # Same member, body and designation (any case or spacing) in an overlapping period: refused, nothing stored.
    for extra in (
        {"designation": "managing trustee", "effective_from": days(-10)},
        {"designation": "Managing Trustee", "effective_from": days(399), "effective_to": days(800)},  # one shared day
        {"designation": "Managing Trustee", "effective_from": days(-500)},  # open-ended, so it overlaps
    ):
        t.appoint(board, member, status=409, **extra)
    assert len(t.get("/appointments")["items"]) == 1
    # A different designation, an adjacent period and a different body are all fine.
    t.appoint(board, member, designation="Chairperson")
    adjacent = t.appoint(board, member, designation="Managing Trustee", effective_from=days(401), effective_to=days(900))
    assert adjacent["tenure_state"] == "FUTURE"
    t.appoint(t.body("FIN", body_type="FINANCE_COMMITTEE"), member, designation="Managing Trustee")

    expired = t.appoint(board, t.member("Dev Rao"), effective_from=days(-400), effective_to=days(-30))
    assert expired["tenure_state"] == "PAST" and expired["status"] == "ACTIVE"
    states = {s: {a["id"] for a in t.get("/appointments", params={"state": s})["items"]} for s in ("CURRENT", "FUTURE", "PAST")}
    assert current["id"] in states["CURRENT"] and adjacent["id"] in states["FUTURE"] and expired["id"] in states["PAST"]
    assert not states["CURRENT"] & (states["FUTURE"] | states["PAST"])  # neither future nor expired is current
    t.get("/appointments", status=422, params={"state": "NONSENSE"})
    assert t.get("/appointments", params={"body_id": board["id"], "office_bearers_only": "true"})["items"] == []


def test_appointment_validation(sessions: Sessions) -> None:
    t = Reg(sessions, "T16D")
    board, member = t.body("BOT", established_on=days(-2000)), t.member()
    for extra in (
        {"effective_to": days(-101)},  # ends before it starts
        {"effective_from": days(-3000)},  # before the body was established
        {"effective_from": "1850-01-01"},
        {"effective_from": iso(TODAY + timedelta(days=3650))},
        {"appointed_on": days(-50)},  # decided after it took effect
        {"designation": "   "},
        {"representation_purpose": "Banking"},  # purpose only for a representative
        {"is_authorized_representative": True},  # a representative needs a purpose
    ):
        t.appoint(board, member, status=422, **extra)
    assert t.get("/appointments")["items"] == []
    same_day = t.appoint(board, member, effective_from=days(-5), effective_to=days(-5))
    assert same_day["effective_from"] == same_day["effective_to"]  # inclusive interval: a one-day tenure
    t.call("POST", "/appointments", {"body_id": board["id"], "person_id": 9_999_999, "designation": "Trustee",
                                     "effective_from": days(-1)}, 404)
    t.call("POST", "/appointments", {"body_id": 9_999_999, "person_id": member["id"], "designation": "Trustee",
                                     "effective_from": days(-1)}, 404)


# ── AC-07 / AC-12: end, reappoint, history, historical onboarding ────────────────────────────


def test_ending_and_reappointment_preserve_history(sessions: Sessions) -> None:
    t = Reg(sessions, "T16E")
    board, member = t.body("BOT"), t.member()
    old = t.appoint(board, member, effective_from=days(-2000), effective_to=days(300), appointment_reference="Deed 2018")
    ended = t.end(old, "RESIGNED", days(-40), reason="Relocated abroad")
    assert ended["status"] == "ENDED" and ended["cessation_kind"] == "RESIGNED" and ended["end_reason"] == "Relocated abroad"
    assert ended["effective_to"] == days(-40) and ended["planned_effective_to"] == days(300)  # the original plan is kept
    assert ended["effective_from"] == old["effective_from"] and ended["appointment_reference"] == "Deed 2018"
    assert ended["tenure_state"] == "PAST"

    t.end(ended, status=409)  # already ended
    t.call("PATCH", f"/appointments/{old['id']}", {"expected_row_version": ended["row_version"], "effective_to": days(10),
                                                  "change_reason": "Rewrite"}, 409)  # history is not rewritten
    # Reappointment is a new record; it cannot reach back into the period already served.
    t.appoint(board, member, status=409, effective_from=days(-100 - 2000))
    again = t.appoint(board, member, effective_from=days(-10), appointment_reference="Resolution 9/2026")
    assert again["id"] != old["id"] and again["tenure_state"] == "CURRENT"
    both = {a["id"]: a for a in t.get("/appointments", params={"person_id": member["id"]})["items"]}
    assert both[old["id"]]["status"] == "ENDED" and both[old["id"]]["effective_to"] == days(-40)

    # The register as of a date returns the membership at that time.
    held = lambda d: {a["id"] for a in t.get("/appointments", params={"as_of": d})["items"]}
    assert held(days(-1000)) == {old["id"]} and held(days(-40)) == {old["id"]}
    assert held(days(-39)) == set() and held(days(-10)) == {again["id"]} and held(days(0)) == {again["id"]}
    overview = t.get("/overview", params={"as_of": days(-1000)})
    assert overview["as_of"] == days(-1000) and overview["today"] == iso(TODAY)
    assert [a["id"] for a in overview["bodies"][0]["appointments"]] == [old["id"]]


def test_completion_cancellation_and_bounds(sessions: Sessions) -> None:
    t = Reg(sessions, "T16F")
    board, member = t.body("BOT"), t.member()
    expired = t.appoint(board, member, effective_from=days(-400), effective_to=days(-30))
    t.end(expired, "TENURE_COMPLETED", days(-31), status=422)  # must fall on the recorded end
    t.end(expired, "RESIGNED", days(-29), status=422)  # not after the recorded end
    t.end(expired, "REMOVED", days(-401), status=422)  # not before it started
    t.end(expired, "RESIGNED", reason=None, status=422)
    t.end(expired, "QUIT", status=422)
    done = t.end(expired, "TENURE_COMPLETED", days(-30), reason=None)
    assert done["status"] == "ENDED" and done["cessation_kind"] == "TENURE_COMPLETED" and done["end_reason"]

    future = t.appoint(board, member, designation="Treasurer", effective_from=days(30), effective_to=days(400))
    t.end(future, status=422)  # nothing to end before it starts
    t.call("POST", f"/appointments/{future['id']}/cancel", {"expected_row_version": future["row_version"] + 5, "reason": "x"}, 409)
    cancelled = t.call("POST", f"/appointments/{future['id']}/cancel",
                       {"expected_row_version": future["row_version"], "reason": "Nomination withdrawn"}, 200).json()
    assert cancelled["status"] == "CANCELLED" and cancelled["cessation_kind"] == "CANCELLED" and cancelled["tenure_state"] == "CANCELLED"
    assert cancelled["effective_from"] == future["effective_from"]  # the record is kept
    assert cancelled["id"] in {a["id"] for a in t.get("/appointments", params={"state": "CANCELLED"})["items"]}
    assert t.get("/appointments", params={"as_of": days(60)})["items"] == []  # never in force
    t.appoint(board, member, designation="Treasurer", effective_from=days(30))  # a cancelled record never blocks
    started = t.appoint(board, member, designation="Secretary", effective_from=days(-5))
    t.call("POST", f"/appointments/{started['id']}/cancel", {"expected_row_version": started["row_version"], "reason": "x"}, 409)
    # A tenure end can be extended with a reason while it is ACTIVE; the planned end is preserved.
    plan = t.appoint(board, member, designation="Auditor liaison", effective_from=days(-5), effective_to=days(100))
    t.call("PATCH", f"/appointments/{plan['id']}", {"expected_row_version": plan["row_version"], "effective_to": days(200)}, 422)
    moved = t.call("PATCH", f"/appointments/{plan['id']}", {"expected_row_version": plan["row_version"], "effective_to": days(200),
                                                           "change_reason": "Term extended"}, 200).json()
    assert moved["effective_to"] == days(200) and moved["planned_effective_to"] == days(100)
    admin = t.call("PATCH", f"/appointments/{plan['id']}", {"expected_row_version": moved["row_version"], "notes": "Noted"}, 200).json()
    assert admin["notes"] == "Noted" and admin["designation"] == "Auditor liaison"
    t.call("PATCH", f"/appointments/{plan['id']}", {"expected_row_version": admin["row_version"], "designation": "Other"}, 422)
    t.call("PATCH", f"/appointments/{plan['id']}", {"expected_row_version": admin["row_version"], "effective_from": days(-9)}, 422)


def test_historical_onboarding_is_recorded_without_rewriting_history(sessions: Sessions) -> None:
    t = Reg(sessions, "T16G")
    board, member = t.body("BOT", established_on=days(-6000)), t.member()
    past = t.appoint(board, member, effective_from=days(-3000), effective_to=days(-1500), appointed_on=days(-3010),
                     appointment_reference="Trust Deed 2018, clause 7")
    assert past["tenure_state"] == "PAST" and past["appointed_on"] == days(-3010) and past["status"] == "ACTIVE"
    ordinary = t.appoint(board, member, effective_from=days(-1499))
    assert ordinary["tenure_state"] == "CURRENT"
    t.appoint(board, member, status=409, effective_from=days(-2000), effective_to=days(-1900))  # inside the recorded tenure
    assert {a["id"] for a in t.get("/appointments", params={"as_of": days(-2500)})["items"]} == {past["id"]}


# ── AC-09: retirement ────────────────────────────────────────────────────────────────────────


def test_a_body_with_unresolved_appointments_cannot_be_retired(sessions: Sessions) -> None:
    t = Reg(sessions, "T16H")
    board, member = t.body("BOT"), t.member()
    current = t.appoint(board, member)
    future = t.appoint(board, member, designation="Treasurer", effective_from=days(30))
    retire = lambda b, status: t.call("POST", f"/bodies/{b['id']}/retire", {"expected_row_version": b["row_version"]}, status)
    retire(board, 409)  # current and future appointments
    t.end(current, "REMOVED", days(-2), reason="Removed by resolution")
    retire(board, 409)  # a future appointment still blocks
    t.call("POST", f"/appointments/{future['id']}/cancel", {"expected_row_version": future["row_version"], "reason": "x"}, 200)
    # Nothing was terminated automatically; an expired appointment that was never closed does not block.
    t.appoint(board, member, designation="Auditor", effective_from=days(-300), effective_to=days(-200))
    retired = retire(t.get(f"/bodies/{board['id']}"), 200).json()
    assert retired["status"] == "RETIRED"
    retire(retired, 409)
    # History stays available; a retired body is closed to new appointments and edits.
    assert len(t.get("/appointments", params={"body_id": board["id"]})["items"]) == 3
    assert any(b["body"]["id"] == board["id"] and b["body"]["status"] == "RETIRED" for b in t.get("/overview")["bodies"])
    t.appoint(board, member, status=409, designation="Chairperson")
    t.call("PATCH", f"/bodies/{board['id']}", {"expected_row_version": retired["row_version"], "name": "X"}, 409)
    t.body("BOT", status=409)  # the code of a retired body is not reused
    with sessions() as db:  # no ordinary API deletes anything
        assert db.scalar(select(func.count()).select_from(InstitutionalBody).where(InstitutionalBody.organization_id == t.org_id)) == 1
    t.call("DELETE", f"/bodies/{board['id']}", None, 405)
    t.call("DELETE", f"/appointments/{current['id']}", None, 405)
    t.call("DELETE", f"/members/{member['id']}", None, 405)


# ── AC-10: representatives, and independence from application access ─────────────────────────


def test_representatives_are_appointments_that_grant_no_access(sessions: Sessions) -> None:
    t = Reg(sessions, "T16I")
    body, rep = t.body("REP", name="Institutional representatives", body_type="CUSTOM"), t.member("Meera Shah")
    with sessions() as db:
        assignments = db.scalar(select(func.count()).select_from(RoleAssignment))
        role_rows = db.scalar(text("SELECT COUNT(*) FROM role_permission"))
        accounts = db.scalar(text("SELECT COUNT(*) FROM user_account"))
    appt = t.appoint(body, rep, designation="Authorized Institutional Representative",
                     is_authorized_representative=True, representation_purpose="Dealings with the Charity Commissioner",
                     effective_from=days(-20), effective_to=days(340), appointment_reference="Board resolution 12/2026")
    assert appt["is_authorized_representative"] and appt["representation_purpose"].startswith("Dealings")
    listed = t.get("/appointments", params={"representatives_only": "true"})["items"]
    assert [a["id"] for a in listed] == [appt["id"]]
    t.call("PATCH", f"/appointments/{appt['id']}", {"expected_row_version": appt["row_version"], "representation_purpose": None}, 422)
    updated = t.call("PATCH", f"/appointments/{appt['id']}", {"expected_row_version": appt["row_version"],
                                                             "representation_purpose": "Tax filings"}, 200).json()
    t.end(updated, "REMOVED", days(-1), reason="Scope withdrawn")
    # Nothing about accounts, roles or permissions changed at any point.
    with sessions() as db:
        assert db.scalar(select(func.count()).select_from(RoleAssignment)) == assignments
        assert db.scalar(text("SELECT COUNT(*) FROM role_permission")) == role_rows
        assert db.scalar(text("SELECT COUNT(*) FROM user_account")) == accounts
    # The same holds for an appointed person who is also a signed-in administrator: roles are untouched.
    linked = t.call("POST", "/members", {"full_name": "Admin Person", "membership_id": t.tenant.admin.membership.id}, 201).json()
    assert linked["person_type"] == "INSTITUTIONAL_MEMBER"
    with sessions() as db:
        before = db.scalar(select(func.count()).select_from(RoleAssignment).where(RoleAssignment.membership_id == t.tenant.admin.membership.id))
    link_appt = t.appoint(body, linked, designation="Trustee")
    t.end(link_appt, "RESIGNED", days(-1))
    with sessions() as db:
        after = db.scalar(select(func.count()).select_from(RoleAssignment).where(RoleAssignment.membership_id == t.tenant.admin.membership.id))
    assert before == after and t.get("/overview")["today"]  # the administrator still signs in and reads


# ── AC-11: authorization and isolation ───────────────────────────────────────────────────────


def test_authorization_is_trust_level_and_isolated(sessions: Sessions) -> None:
    t = Reg(sessions, "T16J")
    board, member = t.body("BOT"), t.member()
    appt = t.appoint(board, member)
    viewer, vh = t.actor("viewer", (VIEW,))
    assert t.get("/bodies", client=viewer, headers=vh)["items"][0]["id"] == board["id"]
    t.get("/overview", client=viewer, headers=vh)
    t.get("/options", client=viewer, headers=vh)
    t.call("POST", "/bodies", {"body_code": "X", "name": "N", "body_type": "CUSTOM"}, 403, client=viewer, headers=vh)
    t.call("POST", "/members", {"full_name": "N"}, 403, client=viewer, headers=vh)
    t.end(appt, status=403, client=viewer, headers=vh)
    manager, mh = t.actor("manager", (MANAGE,))
    t.call("POST", "/bodies", {"body_code": "MGR", "name": "N", "body_type": "CUSTOM"}, 201, client=manager, headers=mh)
    t.get("/bodies", status=403, client=manager, headers=mh)  # managing does not imply viewing

    # Other permissions grant nothing here, including the School committee permissions at Trust level.
    other, oh = t.actor("committee", ("committee.view", "committee.manage", "organization.view", "trust_legal.view"))
    t.get("/bodies", status=403, client=other, headers=oh)
    # A School workspace is refused even with School-level permissions and a School membership.
    school_user, sh = t.actor("school", ("school.view", "committee.view", "committee.manage"), t.s1)
    for path in ("/bodies", "/members", "/appointments", "/overview"):
        t.get(path, status=403, client=school_user, headers=sh)
    t.call("POST", "/bodies", {"body_code": "S", "name": "N", "body_type": "CUSTOM"}, 403, client=school_user, headers=sh)
    # The Trust permissions cannot be held for one School at all.
    with pytest.raises(Exception, match="organization-wide"):
        t.actor("school_bad", (VIEW, MANAGE), t.s1)
    # Unauthenticated callers.
    from fastapi.testclient import TestClient
    from app.main import app
    assert TestClient(app).get(f"{t.url}/bodies").status_code == 401

    # Another Trust's administrator reaches nothing, and nothing leaks by identifier.
    rival = Reg(sessions, "T16J2")
    assert rival.call("GET", "/bodies").json()["items"] == []
    foreign = rival.admin.get(f"/api/v1/organizations/{t.org_id}/governance-register/bodies", headers=rival.ha)
    assert foreign.status_code in (401, 403, 404)
    for path in (f"/bodies/{board['id']}", f"/members/{member['id']}", f"/appointments/{appt['id']}"):
        assert rival.call("GET", path).status_code == 404  # identifiers of another Trust do not resolve
    rival_body, rival_member = rival.body("BOT"), rival.member()
    assert t.appoint(rival_body, member, status=404).status_code == 404  # a body from another Trust
    assert t.appoint(board, rival_member, status=404).status_code == 404  # a member from another Trust
    rival.call("PATCH", f"/bodies/{board['id']}", {"expected_row_version": 1, "name": "Hijack"}, 404)
    rival.call("POST", f"/appointments/{appt['id']}/end", {"expected_row_version": 1, "cessation_kind": "REMOVED",
                                                            "cessation_date": days(-1), "reason": "x"}, 404)
    assert t.get(f"/appointments/{appt['id']}")["status"] == "ACTIVE"


# ── AC-13: concurrency ───────────────────────────────────────────────────────────────────────


def test_concurrent_overlapping_appointments_and_retirement_race_safely(sessions: Sessions) -> None:
    t = Reg(sessions, "T16K")
    board, member = t.body("BOT"), t.member()
    barrier = threading.Barrier(2)

    def record(period: tuple[str, str | None]):
        barrier.wait(5)
        return t.call("POST", "/appointments", {"body_id": board["id"], "person_id": member["id"], "designation": "Trustee",
                                                "effective_from": period[0], "effective_to": period[1]})

    with ThreadPoolExecutor(2) as pool:
        results = [f.result() for f in (pool.submit(record, (days(-10), days(100))), pool.submit(record, (days(50), None)))]
    assert sorted(r.status_code for r in results) == [201, 409], [r.text for r in results]
    assert len(t.get("/appointments")["items"]) == 1

    # An appointment being recorded while its body is retired: exactly one outcome is consistent.
    second = t.body("SECOND", name="Second body")
    barrier2 = threading.Barrier(2)

    def retire():
        barrier2.wait(5)
        return t.call("POST", f"/bodies/{second['id']}/retire", {"expected_row_version": second["row_version"]})

    def appoint():
        barrier2.wait(5)
        return t.call("POST", "/appointments", {"body_id": second["id"], "person_id": member["id"], "designation": "Trustee",
                                                "effective_from": days(-1)})

    with ThreadPoolExecutor(2) as pool:
        r_retire, r_appoint = [f.result() for f in (pool.submit(retire), pool.submit(appoint))]
    assert (r_retire.status_code, r_appoint.status_code) in {(200, 409), (409, 201)}, (r_retire.text, r_appoint.text)
    status = t.get(f"/bodies/{second['id']}")["status"]
    open_appointments = [a for a in t.get("/appointments", params={"body_id": second["id"]})["items"] if a["status"] == "ACTIVE"]
    assert (status == "RETIRED") == (not open_appointments)  # never a retired body with a live appointment


# ── AC-14: audit evidence ────────────────────────────────────────────────────────────────────


def test_mutations_are_audited_without_personal_details(sessions: Sessions) -> None:
    t = Reg(sessions, "T16L")
    board = t.body("BOT")
    member = t.member("Sunita Kulkarni", contact_email="sunita.k@example.org", contact_phone="+91 90000 11111",
                      correspondence_address="77 Garden Lane")
    t.call("PATCH", f"/members/{member['id']}", {"expected_row_version": member["row_version"], "full_name": "Sunita Kulkarni-Rao"}, 200)
    appt = t.appoint(board, member, effective_to=days(300))
    t.call("PATCH", f"/appointments/{appt['id']}", {"expected_row_version": appt["row_version"], "effective_to": days(500),
                                                    "change_reason": "Extended"}, 200)
    refreshed = t.get(f"/appointments/{appt['id']}")
    t.end(refreshed, "RESIGNED", days(-1))
    future = t.appoint(board, member, designation="Treasurer", effective_from=days(10))
    t.call("POST", f"/appointments/{future['id']}/cancel", {"expected_row_version": future["row_version"], "reason": "x"}, 200)
    t.call("PATCH", f"/bodies/{board['id']}", {"expected_row_version": board["row_version"], "description": "Updated"}, 200)
    current_body = t.get(f"/bodies/{board['id']}")
    t.call("POST", f"/bodies/{board['id']}/retire", {"expected_row_version": current_body["row_version"]}, 200)
    with sessions() as db:
        events = db.scalars(
            select(AuditEvent).where(AuditEvent.organization_id == t.org_id, AuditEvent.action_code.like("governance_%")).order_by(AuditEvent.id)
        ).all()
    codes = [e.action_code for e in events]
    assert codes == [
        "governance_body.created", "governance_member.created", "governance_member.updated",
        "governance_appointment.recorded", "governance_appointment.updated", "governance_appointment.ended",
        "governance_appointment.recorded", "governance_appointment.cancelled", "governance_body.updated", "governance_body.retired",
    ]
    payload = str([e.changes_json for e in events])
    for secret in ("Sunita", "sunita.k@example.org", "90000 11111", "Garden Lane"):
        assert secret not in payload
    extended = events[4].changes_json
    assert extended["effective_to"] == {"from": days(300), "to": days(500)}
    assert events[5].changes_json["cessation_kind"] == "RESIGNED"
    assert all(e.subject_kind in {"institutional_body", "institutional_person", "institutional_appointment"} for e in events)


# ── options and database guards (AC-15 in part) ──────────────────────────────────────────────


def test_options_list_suggestions_without_restricting_designations(sessions: Sessions) -> None:
    t = Reg(sessions, "T16M")
    options = t.get("/options")
    assert "Trustee" in options["suggested_designations"] and "BOARD_OF_TRUSTEES" in options["body_types"]
    assert options["cessation_kinds"] == ["RESIGNED", "REMOVED", "TENURE_COMPLETED"]
    board, member = t.body("BOT"), t.member()
    custom = t.appoint(board, member, designation="Patron-in-Chief (Honorary)")  # institution-specific terminology
    assert custom["designation"] == "Patron-in-Chief (Honorary)"


def test_database_guards_and_grants(sessions: Sessions) -> None:
    t = Reg(sessions, "T16N")
    board, member = t.body("BOT"), t.member()
    appt = t.appoint(board, member, effective_to=days(100))
    # Immutable facts carry no UPDATE grant for the application account.
    for statement in (
        "UPDATE institutional_body SET body_code = 'ZZ' WHERE id = :b",
        "UPDATE institutional_body SET scope_type = 'SCHOOL' WHERE id = :b",
        "UPDATE institutional_appointment SET planned_effective_to = NULL WHERE id = :a",
        "UPDATE institutional_appointment SET is_authorized_representative = 1 WHERE id = :a",
        "UPDATE institutional_appointment SET appointed_on = '2001-01-01' WHERE id = :a",
        "DELETE FROM institutional_appointment WHERE id = :a",
        "DELETE FROM institutional_body WHERE id = :b",
        "DELETE FROM institutional_person WHERE id = :p",
    ):
        with pytest.raises(DBAPIError):
            with sessions() as db, db.begin():
                db.execute(text(statement), {"a": appt["id"], "b": board["id"], "p": member["id"]})
    # Constraints hold even for the migration account.
    migrator = sessions.kw["info"]["migrator"]
    for statement in (
        "UPDATE institutional_appointment SET status = 'ENDED', cessation_kind = 'CANCELLED' WHERE id = :a",
        "UPDATE institutional_appointment SET status = 'ACTIVE', cessation_kind = 'RESIGNED' WHERE id = :a",
        "UPDATE institutional_appointment SET is_authorized_representative = 1 WHERE id = :a",
        "UPDATE institutional_appointment SET representation_purpose = 'x' WHERE id = :a",
        "UPDATE institutional_appointment SET effective_to = '1990-01-01' WHERE id = :a",
        "UPDATE institutional_appointment SET body_id = 999999999 WHERE id = :a",
        "UPDATE institutional_body SET body_type = 'NOPE' WHERE id = :b",
        "INSERT INTO institutional_body (organization_id, scope_type, body_code, name, body_type, status, row_version) "
        "VALUES (:o, 'TENANT', 'BOT', 'Duplicate', 'CUSTOM', 'ACTIVE', 1)",
    ):
        with pytest.raises(DBAPIError):
            with migrator() as db, db.begin():
                db.execute(text(statement), {"a": appt["id"], "b": board["id"], "o": t.org_id})
    with sessions() as db:
        row = db.get(InstitutionalAppointment, appt["id"])
        assert row.status == "ACTIVE" and row.cessation_kind is None and row.planned_effective_to == TODAY + timedelta(days=100)
