"""SCH-FE-011-R1: calendar entry description and working-day flag amendments are audited (RISK-SF-007)."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.audit.models import AuditEvent
from tests.org_support import Sessions
from tests.test_sch_policy_002 import School

pytestmark = pytest.mark.integration

ACTION = "academic.calendar.update"
DAY = "2026-07-01"  # a Wednesday


class Calendar(School):
    def __init__(self, sessions: Sessions, *, active: bool = True) -> None:
        super().__init__(sessions)
        self.record = self.year("Y", "2026-04-01", "2027-03-31", self.config("MAIN"))
        self.entries = f"{self.base}/academic-years/{self.record['id']}/calendar-entries"
        made = self.client.post(
            self.entries,
            json={"title": "Exception", "entry_type": "WORKING_DAY_EXCEPTION", "starts_on": DAY, "ends_on": DAY, "is_working_day": False},
        )
        assert made.status_code == 201, made.text
        self.entry = made.json()
        if active:
            assert self.act(self.record, "ACTIVATE").status_code == 200

    def amend(self, client=None, **changes):
        rows = self.client.get(self.entries).json()["items"]
        version = next(r["row_version"] for r in rows if r["id"] == self.entry["id"])
        return (client or self.client).patch(f"{self.entries}/{self.entry['id']}", json={"expected_row_version": version, **changes})

    def events(self) -> list[AuditEvent]:
        with self.sessions() as db:
            query = select(AuditEvent).where(AuditEvent.action_code == ACTION, AuditEvent.subject_id == self.entry["id"])
            return list(db.scalars(query.order_by(AuditEvent.id)).all())

    def working(self) -> bool:
        return self.client.get(f"{self.base}/working-day-resolution", params={"target_date": DAY}).json()["is_working_day"]


@pytest.mark.parametrize(
    "changes,recorded",
    [
        ({"description": "Reason"}, {"description": {"from": None, "to": "Reason"}}),
        ({"is_working_day": True}, {"is_working_day": {"from": False, "to": True}}),
        (
            {"description": "Reason", "is_working_day": True},
            {"description": {"from": None, "to": "Reason"}, "is_working_day": {"from": False, "to": True}},
        ),
    ],
)
def test_the_amendment_is_persisted_once_with_old_and_new_values(sessions: Sessions, changes, recorded) -> None:
    s = Calendar(sessions)
    assert s.events() == []
    response = s.amend(**changes)
    assert response.status_code == 200, response.text

    [event] = s.events()
    assert event.changes_json == recorded
    assert (event.actor_id, event.outcome) == (s.user, "SUCCESS")
    assert (event.organization_id, event.school_id) == (s.entry["organization_id"], s.entry["school_id"])
    assert event.correlation_id

    assert s.amend(**changes).status_code == 200
    assert len(s.events()) == 1


def test_previously_audited_attributes_and_clearing_values(sessions: Sessions) -> None:
    s = Calendar(sessions)
    assert s.amend(title="Renamed").status_code == 200
    assert s.events()[-1].changes_json == {"title": {"from": "Exception", "to": "Renamed"}}
    assert s.amend(description="Reason").status_code == 200
    assert s.amend(description=None, is_working_day=None).status_code == 200
    assert s.events()[-1].changes_json == {"description": {"from": "Reason", "to": None}, "is_working_day": {"from": False, "to": None}}


def test_resolution_follows_the_flag_on_an_effective_year(sessions: Sessions) -> None:
    s = Calendar(sessions)
    assert s.working() is False
    assert s.amend(is_working_day=True).status_code == 200
    assert s.working() is True
    assert s.amend(is_working_day=False).status_code == 200
    assert s.working() is False


def test_a_draft_year_amendment_is_audited_and_still_decides_nothing(sessions: Sessions) -> None:
    s = Calendar(sessions, active=False)
    assert s.working() is True
    assert s.amend(is_working_day=True).status_code == 200
    assert s.amend(is_working_day=False).status_code == 200
    assert s.working() is True
    assert len(s.events()) == 2


def test_refused_amendments_write_no_event(sessions: Sessions) -> None:
    s = Calendar(sessions)
    invalid = s.amend(description="x", is_working_day=True, starts_on="2030-01-01", ends_on="2030-01-01")
    assert invalid.status_code == 422, invalid.text
    stranger = School(sessions).client
    assert s.amend(client=stranger, description="x", is_working_day=True).status_code in (403, 404)
    assert s.act(s.record, "CLOSE").status_code == 200
    assert s.amend(description="x", is_working_day=True).status_code == 409
    assert s.events() == []
    assert s.working() is False
