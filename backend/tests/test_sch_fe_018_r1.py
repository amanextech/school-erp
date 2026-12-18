"""SCH-FE-018-R1: every supported academic unit amendment is audited (RISK-SF-006)."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.audit.models import AuditEvent
from tests.org_support import Sessions
from tests.test_sch_policy_002 import School

pytestmark = pytest.mark.integration


class Structure(School):
    def __init__(self, sessions: Sessions) -> None:
        super().__init__(sessions)
        made = self.client.post(f"{self.base}/academic-configs", json={"config_code": "STD", "name": "Standard", "effective_from": "2026-04-01"})
        assert made.status_code == 201, made.text
        self.config_url = f"{self.base}/academic-configs/{made.json()['id']}"
        self.level = self.add("levels", level_code="L", name="Level")
        self.cls = self.add("classes", class_code="C", name="Class", level_id=self.level["id"])
        self.section = self.add("sections", class_id=self.cls["id"], section_code="A", name="A")

    def add(self, kind: str, **body) -> dict:
        response = self.client.post(f"{self.config_url}/{kind}", json=body)
        assert response.status_code == 201, response.text
        return response.json()

    def amend(self, kind: str, unit: dict, client=None, **changes):
        rows = self.client.get(f"{self.config_url}/{kind}").json()["items"]
        version = next(r["row_version"] for r in rows if r["id"] == unit["id"])
        return (client or self.client).patch(f"{self.config_url}/{kind}/{unit['id']}", json={"expected_row_version": version, **changes})

    def events(self, action: str) -> list[AuditEvent]:
        with self.sessions() as db:
            return list(db.scalars(select(AuditEvent).where(AuditEvent.action_code == action).order_by(AuditEvent.id)).all())


DATES = {"effective_from": "2026-06-01", "effective_to": "2027-04-01"}
DATE_CHANGES = {key: {"from": None, "to": value} for key, value in DATES.items()}
CASES = [
    ("levels", "level", "academic.level.update", DATES, DATE_CHANGES),
    ("classes", "cls", "academic.class.update", DATES, DATE_CHANGES),
    ("sections", "section", "academic.section.update", DATES, DATE_CHANGES),
    ("classes", "cls", "academic.class.update", {"display_order": 4}, {"display_order": {"from": 1, "to": 4}}),
    ("sections", "section", "academic.section.update", {"display_order": 4}, {"display_order": {"from": 1, "to": 4}}),
]


@pytest.mark.parametrize("kind,attr,action,changes,recorded", CASES)
def test_amending_only_dates_or_order_writes_one_event(sessions: Sessions, kind, attr, action, changes, recorded) -> None:
    s = Structure(sessions)
    unit = getattr(s, attr)
    assert s.events(action) == []
    response = s.amend(kind, unit, **changes)
    assert response.status_code == 200, response.text

    [event] = s.events(action)
    assert event.changes_json == recorded
    assert (event.actor_id, event.subject_id, event.outcome) == (s.user, unit["id"], "SUCCESS")
    assert event.organization_id == unit["organization_id"] and event.school_id == unit["school_id"]
    assert event.correlation_id

    assert s.amend(kind, unit, **changes).status_code == 200  # nothing changes: no further event
    assert len(s.events(action)) == 1


def test_several_attributes_share_one_event_and_earlier_ones_are_still_recorded(sessions: Sessions) -> None:
    s = Structure(sessions)
    assert s.amend("sections", s.section, name="Renamed", capacity=30, display_order=2, effective_from="2026-06-01").status_code == 200
    [event] = s.events("academic.section.update")
    assert set(event.changes_json) == {"name", "capacity", "display_order", "effective_from"}
    assert event.changes_json["name"] == {"from": "A", "to": "Renamed"}
    assert s.amend("levels", s.level, name="Renamed level").status_code == 200
    assert s.events("academic.level.update")[0].changes_json == {"name": {"from": "Level", "to": "Renamed level"}}


def test_refused_amendments_write_no_event(sessions: Sessions) -> None:
    s = Structure(sessions)
    for kind, unit in (("levels", s.level), ("classes", s.cls), ("sections", s.section)):
        inverted = s.amend(kind, unit, effective_from="2027-01-01", effective_to="2026-01-01")
        assert inverted.status_code == 422, inverted.text
        stranger = School(sessions).client
        assert s.amend(kind, unit, client=stranger, **DATES).status_code in (403, 404)
    for action in ("academic.level.update", "academic.class.update", "academic.section.update"):
        assert s.events(action) == []
