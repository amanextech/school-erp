"""RBAC-DB-BE-REMEDIATION-001-R1: the entitlement explanation against real HTTP enforcement."""

from __future__ import annotations

import dataclasses

import pytest
from test_student_lifecycle import L
from test_trust_api import _bind_and_issue, _client_for

from app.entitlements import service as ent_service
from app.entitlements.catalogue import EXPIRY_EXEMPT_PERMISSIONS
from tests import org_support as sup
from tests.org_support import Sessions

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]

# The approved compliance exemptions, exactly.
APPROVED_EXEMPT = {
    "student_consent.view", "student_consent.record", "student_consent.configure",
    "student_privacy.view", "student_privacy.submit", "student_privacy.review", "student_privacy.approve",
    "student_retention.view", "student_retention.manage", "student_retention.approve",
}
COMPLIANCE = ("student.view", "student_privacy.view", "student_privacy.submit",
              "student_report.view", "student_report.export", "student_roster.view")

PHASES = (
    # name, SQL applied to the Trust's entitlement row, reported state
    ("active", "status='ACTIVE', starts_at=UTC_TIMESTAMP(6) - INTERVAL 1 DAY, ends_at=NULL", "ACTIVE"),
    ("never", None, "NEVER_ENTITLED"),
    ("scheduled", "status='ACTIVE', starts_at=UTC_TIMESTAMP(6) + INTERVAL 5 DAY, ends_at=NULL", "SCHEDULED"),
    ("expired", "status='ACTIVE', starts_at=UTC_TIMESTAMP(6) - INTERVAL 2 DAY,"
                " ends_at=UTC_TIMESTAMP(6) - INTERVAL 1 DAY", "EXPIRED"),
    ("restricted", "status='RESTRICTED'", "RESTRICTED"),
    ("revoked", "status='REVOKED'", "REVOKED"),
    ("unverified", "status='ACTIVE', starts_at=UTC_TIMESTAMP(6) - INTERVAL 1 DAY,"
                   " ends_at=UTC_TIMESTAMP(6) + INTERVAL 30 DAY", "TIME_UNVERIFIED"),
)


class Enforced(L):
    def __init__(self, sessions: Sessions) -> None:
        super().__init__(sessions)
        self.people["comp"] = sup.make_principal(sessions, self.t, "comp", 0, permissions=COMPLIANCE)
        names = ("Anika Rao", "Bhavesh Iyer", "Charu Menon", "Dev Kulkarni", "Esha Banerjee", "Farhan Ali", "Gauri Nair")
        self.pupils = [self.enrolled(n)[0] for n in names]
        first = self.enrolled("Harish Pillai")[0]
        pending = self.request(first)
        assert pending.status_code == 201, pending.text
        self.pending = pending.json()
        self.row = sup.sql(sessions, "SELECT id FROM organization_module_entitlement WHERE organization_id=:o",
                           o=self.org)[0][0]
        self.admin = _client_for(sessions)
        self.admin.cookies.set("school_erp_session", _bind_and_issue(sessions, self.t.admin.user_id, "r1-ent"))

    def set_entitlement(self, change: str | None, row: int | None = None) -> None:
        row = row or self.row
        if change is None:
            # Point the row at another module: the Trust then has never held Student Management.
            change = ("module_id=(SELECT id FROM module_catalogue WHERE module_code='STUDENT_FEES'),"
                      " status='ACTIVE', ends_at=NULL")
        else:
            change = ("module_id=(SELECT id FROM module_catalogue WHERE module_code='STUDENT_MANAGEMENT'), " + change)
        sup.sql(self.sessions, f"UPDATE organization_module_entitlement SET {change} WHERE id=:i", i=row)

    def explain(self, who: str, code: str, school: int | None = None) -> dict:
        r = self.admin.get(
            f"/api/v1/organizations/{self.org}/members/{self.people[who].membership.id}/effective-access",
            params={"permission": code, "school_id": school or self.s0},
        )
        assert r.status_code == 200, r.text
        return r.json()


def _run_phase(w: Enforced, index: int, name: str) -> dict:
    """(permission, person) -> (HTTP status, whether the route is a write)."""
    return {
        ("student.view", "comp"): (w.client("comp").get(w.url(None, "/students")), False),
        ("student_transfer.request", "life"): (w.request(w.pupils[index]), True),
        # A stale row version: past entitlement the request conflicts and changes nothing.
        ("student_transfer.decide", "dest"): (w.decide(w.pending["id"], w.pending["row_version"] + 9), True),
        ("student_report.export", "comp"): (
            w.client("comp").get(w.url(None, f"/student-reports/ENROLLMENT/export?academic_year_id={w.y1}")), False),
        ("student_privacy.submit", "comp"): (
            w.post("comp", None, "/student-privacy-requests", student_id=w.pupils[index], category="ACCESS",
                   requester_kind="STUDENT", details=f"copy of my record ({name})"), True),
    }


SUCCESS = {"student.view": 200, "student_transfer.request": 201, "student_transfer.decide": 409,
           "student_report.export": 200, "student_privacy.submit": 201}


def test_explanation_matches_http_enforcement_in_every_state(sessions: Sessions, monkeypatch):
    assert EXPIRY_EXEMPT_PERMISSIONS == APPROVED_EXEMPT
    w = Enforced(sessions)
    real_marks = ent_service.current_marks
    seen = []
    for index, (name, change, state) in enumerate(PHASES):
        w.set_entitlement(change)
        if name == "unverified":
            monkeypatch.setattr(ent_service, "current_marks",
                                lambda s: dataclasses.replace(real_marks(s), verified=False))
        for (code, who), (response, write) in _run_phase(w, index, name).items():
            explained = w.explain(who, code, w.s1 if who == "dest" else None)
            assert explained["allowed"] is True, (name, code, "the stored permission stays")
            entitlement = explained["entitlement"]
            assert entitlement["state"] == state, (name, code)
            availability = entitlement["availability"]
            usable = availability == "AVAILABLE" or (availability == "HISTORICAL_READ_ONLY" and not write)
            expected = SUCCESS[code] if usable else 403
            assert response.status_code == expected, (name, code, availability, response.text)
            seen.append((name, code, availability, response.status_code))
    exempt = {(n, a, s) for n, c, a, s in seen if c == "student_privacy.submit"}
    assert ("expired", "AVAILABLE", 201) in exempt and ("restricted", "BLOCKED", 403) in exempt
    assert ("expired", "HISTORICAL_READ_ONLY", 200) in {
        (n, a, s) for n, c, a, s in seen if c == "student_report.export"}


def test_exempt_operation_still_needs_the_permission(sessions: Sessions):
    w = Enforced(sessions)
    w.set_entitlement(PHASES[3][1])
    refused = w.post("viewer0", None, "/student-privacy-requests", student_id=w.pupils[0], category="ACCESS",
                     requester_kind="STUDENT", details="x")
    assert refused.status_code == 403, refused.text
    assert w.explain("viewer0", "student_privacy.submit")["allowed"] is False


def test_transfer_needs_the_other_school_too_and_the_explanation_says_so(sessions: Sessions):
    w = Enforced(sessions)
    sup.sql(sessions, "UPDATE organization_module_entitlement SET scope_type='SCHOOL', school_id=:s WHERE id=:i",
            s=w.s0, i=w.row)
    refused = w.request(w.pupils[0])
    assert refused.status_code == 403, refused.text
    entitlement = w.explain("life", "student_transfer.request")["entitlement"]
    assert entitlement["availability"] == "AVAILABLE" and entitlement["requires_partner_school"] is True
    decision = w.decide(w.pending["id"], w.pending["row_version"] + 9)
    assert decision.status_code == 403, decision.text
    assert w.explain("dest", "student_transfer.decide", w.s1)["entitlement"]["availability"] == "BLOCKED"
    assert w.explain("comp", "student.view")["entitlement"]["requires_partner_school"] is False
