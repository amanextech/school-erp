"""SCH-POLICY-002: academic year overlap and effective-year integrity, over HTTP against MariaDB."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_trust_api import _bind_and_issue, _client_for

pytestmark = pytest.mark.integration


class School:
    def __init__(self, sessions: Sessions) -> None:
        tenant = sup.make_tenant(sessions, "AcademicYear")
        self.sessions = sessions
        self.user = tenant.admin.user_id
        self.client = self.signed_in()
        self.base = f"/api/v1/organizations/{tenant.organization.id}/schools/{tenant.schools[0].id}"

    def signed_in(self) -> TestClient:
        self.sign_ins = getattr(self, "sign_ins", 0) + 1
        client = _client_for(self.sessions)
        client.cookies.set("school_erp_session", _bind_and_issue(self.sessions, self.user, f"ay{self.sign_ins}"))
        return client

    def config(self, code: str) -> int:
        made = self.client.post(f"{self.base}/academic-configs", json={"config_code": code, "name": code, "effective_from": "2020-01-01"})
        assert made.status_code == 201, made.text
        active = self.client.post(
            f"{self.base}/academic-configs/{made.json()['id']}/activate", json={"expected_row_version": made.json()["row_version"]}
        )
        assert active.status_code == 200, active.text
        return made.json()["id"]

    def create(self, code: str, starts: str, ends: str, config: int | None = None, client: TestClient | None = None):
        body = {"year_code": code, "name": code, "starts_on": starts, "ends_on": ends, "academic_config_id": config}
        return (client or self.client).post(f"{self.base}/academic-years", json=body)

    def year(self, code: str, starts: str, ends: str, config: int | None = None) -> dict:
        made = self.create(code, starts, ends, config)
        assert made.status_code == 201, made.text
        return made.json()

    def patch(self, year: dict, **changes):
        current = self.client.get(f"{self.base}/academic-years/{year['id']}").json()
        return self.client.patch(f"{self.base}/academic-years/{year['id']}", json={"expected_row_version": current["row_version"], **changes})

    def act(self, year: dict, action: str):
        current = self.client.get(f"{self.base}/academic-years/{year['id']}").json()
        return self.client.post(
            f"{self.base}/academic-years/{year['id']}/lifecycle", json={"expected_row_version": current["row_version"], "action": action}
        )


def _refused(response, text: str) -> None:
    assert response.status_code == 409, response.text
    assert text in response.text, response.text


def test_creation_and_amendment_refuse_overlap_and_allow_adjacent(sessions: Sessions) -> None:
    s = School(sessions)
    cfg = s.config("MAIN")
    first = s.year("Y26", "2026-04-01", "2027-03-31", cfg)
    _refused(s.create("SAME", "2026-04-01", "2027-03-31", cfg), "overlap academic year Y26")
    _refused(s.create("ONEDAY", "2027-03-31", "2028-03-30", cfg), "overlap academic year Y26")
    _refused(s.create("NOCFG", "2026-06-01", "2026-07-01"), "overlap academic year Y26")
    second = s.year("Y27", "2027-04-01", "2028-03-31", cfg)  # adjacent, prepared ahead
    s.year("Y25", "2025-04-01", "2026-03-31")  # adjacent on the other side

    _refused(s.patch(second, starts_on="2027-03-31"), "overlap academic year Y26")
    _refused(s.patch(first, ends_on="2027-04-01"), "overlap academic year Y27")
    assert s.patch(second, name="Renamed").status_code == 200
    assert s.patch(second, starts_on="2027-04-02").status_code == 200


def test_distinct_configurations_may_share_planning_dates_but_only_one_is_in_effect(sessions: Sessions) -> None:
    s = School(sessions)
    cbse, gseb = s.config("CBSE"), s.config("GSEB")
    a = s.year("A26", "2026-04-01", "2027-03-31", cbse)
    b = s.year("B26", "2026-06-01", "2027-05-31", gseb)
    _refused(s.patch(b, academic_config_id=cbse), "different academic configuration")
    _refused(s.patch(b, academic_config_id=None), "different academic configuration")
    assert s.act(a, "ACTIVATE").status_code == 200
    _refused(s.act(b, "ACTIVATE"), "Only one academic year can apply")
    # A closed year still answers for its dates, so it cannot be silently replaced.
    assert s.act(a, "CLOSE").status_code == 200
    _refused(s.act(b, "ACTIVATE"), "Only one academic year can apply")
    later = s.year("B27", "2027-06-01", "2028-05-31", gseb)
    assert s.act(later, "ACTIVATE").status_code == 200
    _refused(s.patch(later, starts_on="2027-03-01"), "Only one academic year can apply")
    assert s.client.get(f"{s.base}/academic-years/{a['id']}").json()["status"] == "CLOSED"


def test_abandoned_drafts_are_ignored_and_recorded_overlaps_cannot_grow(sessions: Sessions) -> None:
    s = School(sessions)
    cfg = s.config("MAIN")
    abandoned = s.year("OLD", "2026-04-01", "2027-03-31", cfg)
    assert s.act(abandoned, "ARCHIVE").status_code == 200
    kept = s.year("NEW", "2026-04-01", "2027-03-31", cfg)

    # A pair that predates the rule, written past the service.
    other = s.year("FAR", "2030-04-01", "2031-03-31", cfg)
    sup.sql(sessions, "UPDATE academic_year SET starts_on = '2027-01-01', ends_on = '2027-12-31' WHERE id = :i", i=other["id"])
    assert s.patch(other, name="Still editable").status_code == 200
    _refused(s.patch(other, starts_on="2026-12-01"), "overlap academic year NEW")
    assert s.patch(other, starts_on="2027-02-01").status_code == 200  # shrinking the overlap
    assert s.patch(other, starts_on="2027-04-01").status_code == 200
    assert s.act(kept, "ACTIVATE").status_code == 200


def test_resolution_and_draft_calendar_follow_the_one_effective_year(sessions: Sessions) -> None:
    s = School(sessions)
    a_cfg, b_cfg = s.config("A"), s.config("B")
    live = s.year("LIVE", "2026-04-01", "2027-03-31", a_cfg)
    draft = s.year("PLAN", "2026-04-01", "2027-03-31", b_cfg)
    assert s.act(live, "ACTIVATE").status_code == 200
    entry = {"title": "Holiday", "entry_type": "HOLIDAY", "starts_on": "2026-07-01", "ends_on": "2026-07-01"}
    assert s.client.post(f"{s.base}/academic-years/{draft['id']}/calendar-entries", json=entry).status_code == 201
    day = s.client.get(f"{s.base}/working-day-resolution", params={"target_date": "2026-07-01"}).json()
    assert day["is_working_day"] is True and day["calendar_entry_id"] is None


@pytest.mark.parametrize("action", ["create", "activate"])
def test_concurrent_requests_cannot_both_establish_a_conflict(sessions: Sessions, action: str) -> None:
    s = School(sessions)
    clients = [s.signed_in() for _ in range(2)]
    for attempt in range(3):
        year = 2040 + attempt * 2
        if action == "create":
            cfg = s.config(f"C{attempt}")
            calls = [
                lambda i=i, c=c: s.create(f"R{attempt}-{i}", f"{year}-04-01", f"{year + 1}-03-31", cfg, c)
                for i, c in enumerate(clients)
            ]
            won = 201
        else:
            years = [s.year(f"P{attempt}-{i}", f"{year}-04-01", f"{year + 1}-03-31", s.config(f"P{attempt}{i}")) for i in range(2)]
            calls = [
                lambda y=y, c=c: c.post(
                    f"{s.base}/academic-years/{y['id']}/lifecycle",
                    json={"expected_row_version": y["row_version"], "action": "ACTIVATE"},
                )
                for y, c in zip(years, clients)
            ]
            won = 200
        with ThreadPoolExecutor(2) as pool:
            codes = sorted(f.result().status_code for f in [pool.submit(call) for call in calls])
        assert codes == [won, 409], codes


def test_rollover_cannot_create_a_year_overlapping_its_source(sessions: Sessions) -> None:
    s = School(sessions)
    source = s.year("SRC", "2026-04-01", "2027-03-31", s.config("MAIN"))
    body = {
        "source_academic_year_id": source["id"],
        "destination_year_code": "NEXT",
        "destination_year_name": "Next",
        "destination_starts_on": "2027-03-01",
        "destination_ends_on": "2028-02-29",
        "destination_config_code": "MAIN-NEXT",
        "destination_config_name": "Next",
        "selected_categories": ["CONFIG_HIERARCHY"],
    }
    url = f"{s.base}/academic-rollovers"
    preview = s.client.post(f"{url}/preview", json=body)
    assert preview.status_code == 200, preview.text
    assert preview.json()["can_execute"] is False
    assert "DESTINATION_YEAR_OVERLAP" in [c["code"] for c in preview.json()["conflicts"]]
    _refused(s.client.post(url, json={**body, "idempotency_key": "overlap"}), "overlap academic year SRC")
    assert len(s.client.get(f"{s.base}/academic-years").json()["items"]) == 1

    clear = {**body, "destination_starts_on": "2027-04-01", "destination_ends_on": "2028-03-31"}
    done = s.client.post(url, json={**clear, "idempotency_key": "adjacent"})
    assert done.status_code == 201, done.text
