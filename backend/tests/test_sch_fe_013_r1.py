"""SCH-FE-013-R1: integrity of academic progression rules (RISK-SF-008)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from tests.org_support import Sessions
from tests.test_sch_policy_002 import School

pytestmark = pytest.mark.integration


class Rules(School):
    """One draft configuration: plain classes 10-12, stream classes 11S and 12S, streams SCI and COM."""

    def __init__(self, sessions: Sessions) -> None:
        super().__init__(sessions)
        made = self.client.post(f"{self.base}/academic-configs", json={"config_code": "STD", "name": "STD", "effective_from": "2020-01-01"})
        assert made.status_code == 201, made.text
        self.cfg = made.json()["id"]
        self.url = f"{self.base}/academic-progression-rules"
        self.classes = {
            code: self._unit("classes", {"class_code": code, "name": code, "allows_streams": code.endswith("S")})
            for code in ("10", "11", "12", "11S", "12S")
        }
        self.streams = {code: self._unit("streams", {"stream_code": code, "name": code}) for code in ("SCI", "COM")}

    def _unit(self, kind: str, body: dict) -> int:
        made = self.client.post(f"{self.base}/academic-configs/{self.cfg}/{kind}", json=body)
        assert made.status_code == 201, made.text
        return made.json()["id"]

    def body(self, source: str, target: str | None, *, outcome="PROMOTE", stream=None, to_stream=None, start="2025-04-01", end=None, **more) -> dict:
        return {
            "config_id": self.cfg,
            "rule_name": f"{source} to {target}",
            "source_class_id": self.classes[source],
            "source_stream_id": self.streams[stream] if stream else None,
            "outcome_type": outcome,
            "target_class_id": self.classes[target] if target else None,
            "target_stream_id": self.streams[to_stream] if to_stream else None,
            "effective_from": start,
            "effective_to": end,
            **more,
        }

    def add(self, source, target, client=None, **kw):
        return (client or self.client).post(self.url, json=self.body(source, target, **kw))

    def draft(self, source, target, **kw) -> dict:
        made = self.add(source, target, **kw)
        assert made.status_code == 201, made.text
        return made.json()

    def move(self, rule: dict, action="activate", client=None):
        return (client or self.client).post(f"{self.url}/{rule['id']}/{action}", json={"expected_row_version": rule["row_version"]})

    def active(self, source, target, **kw) -> dict:
        moved = self.move(self.draft(source, target, **kw))
        assert moved.status_code == 200, moved.text
        return moved.json()


def _refused(response, text: str, status: int = 409) -> None:
    assert response.status_code == status, response.text
    assert text in response.text, response.text


# --- POL-01 duplicates -------------------------------------------------------

@pytest.mark.parametrize("default", [True, False])
def test_an_identical_overlapping_rule_is_refused(sessions: Sessions, default: bool) -> None:
    s = Rules(sessions)
    first = s.draft("10", "11", is_default=default)
    _refused(s.add("10", "11", is_default=default), "identical")
    _refused(s.add("10", "11", is_default=not default, start="2026-04-01", requires_approval=True), "identical")
    assert s.move(first).status_code == 200
    _refused(s.add("10", "11", is_default=default), "identical")


def test_distinct_and_non_overlapping_rules_remain_permitted(sessions: Sessions) -> None:
    s = Rules(sessions)
    s.active("10", "11", start="2024-04-01", end="2025-04-01")
    s.active("10", "11", start="2025-04-01")  # adjacent period
    s.active("10", "12", outcome="ALTERNATIVE_PATHWAY", is_default=False)
    s.active("10", "11", outcome="ALTERNATIVE_PATHWAY", is_default=False)
    s.active("10", "11", is_default=False, criteria_json={"track": "bridge"})
    cancelled = s.draft("11", "12")
    assert s.move(cancelled, "retire").json()["status"] == "CANCELLED"
    s.active("11", "12")


# --- POL-02 cycles -----------------------------------------------------------

def test_a_multi_class_cycle_is_refused_at_activation_and_a_chain_is_not(sessions: Sessions) -> None:
    s = Rules(sessions)
    s.active("10", "11")
    s.active("11", "12")
    closing = s.draft("12", "10")
    _refused(s.move(closing), "circular")
    _refused(s.move(s.draft("11", "10", outcome="ALTERNATIVE_PATHWAY", is_default=False)), "circular")
    assert s.active("10", "10", outcome="RETAIN", is_default=False)["status"] == "ACTIVE"
    assert s.active("12", None, outcome="GRADUATE", is_default=False)["status"] == "ACTIVE"


def test_rules_that_never_apply_together_do_not_form_a_cycle(sessions: Sessions) -> None:
    s = Rules(sessions)
    s.active("10", "11", start="2020-04-01", end="2021-04-01")
    s.active("11", "10", start="2021-04-01", end="2022-04-01")
    # Each pair below overlaps somewhere, but the three never on one date.
    s.active("10", "11", start="2023-01-01", end="2023-06-01")
    s.active("11", "12", start="2023-05-01", end="2023-12-01")
    s.active("12", "10", start="2023-11-01", end="2024-02-01")


def test_a_retired_rule_no_longer_closes_a_cycle_from_today(sessions: Sessions) -> None:
    s = Rules(sessions)
    old = s.active("10", "11")
    retired = s.move(old, "retire").json()
    assert retired["status"] == "RETIRED" and retired["effective_from"] == "2025-04-01"
    s.active("11", "10", start=retired["effective_to"])
    _refused(s.move(s.draft("11", "10", start="2025-05-01", end="2025-06-01", is_default=False, outcome="ALTERNATIVE_PATHWAY")), "circular")


def test_streams_decide_whether_rules_link(sessions: Sessions) -> None:
    s = Rules(sessions)
    s.active("11S", "12S", stream="SCI", to_stream="SCI")
    s.active("12S", "11S", stream="COM", to_stream="COM")  # another stream: no cycle
    _refused(s.move(s.draft("12S", "11S", stream="SCI", to_stream="SCI")), "circular")
    # Changing stream within a class is not progression, but a chain through it is.
    s.active("12S", "12S", stream="SCI", to_stream="COM", outcome="ALTERNATIVE_PATHWAY", is_default=False)
    s.active("12S", "12S", stream="COM", to_stream="SCI", outcome="ALTERNATIVE_PATHWAY", is_default=False)


# --- POL-03 streams and POL-04 graduation ------------------------------------

def test_streams_must_suit_their_class(sessions: Sessions) -> None:
    s = Rules(sessions)
    _refused(s.add("10", "11S", stream="SCI"), "does not allow streams", 422)
    _refused(s.add("11S", "12", stream="SCI", to_stream="SCI"), "does not allow streams", 422)
    s.active("10", "11S", to_stream="SCI")
    s.active("11S", "12S", stream="SCI", to_stream="SCI")
    s.active("11S", "12")


def test_graduation_is_terminal(sessions: Sessions) -> None:
    s = Rules(sessions)
    _refused(s.add("12", "11", outcome="GRADUATE"), "target_class_id", 422)
    _refused(s.add("12S", None, outcome="GRADUATE", to_stream="SCI"), "target_stream_id", 422)
    assert s.active("12S", None, outcome="GRADUATE", stream="SCI")["status"] == "ACTIVE"


# --- POL-05, POL-06 and the existing backdating restriction ------------------

def test_history_is_kept_and_a_locked_configuration_still_refuses_backdating(sessions: Sessions) -> None:
    s = Rules(sessions)
    rule = s.active("10", "11")
    assert s.move(rule, "retire").status_code == 200
    [kept] = s.client.get(s.url).json()["items"]
    assert (kept["status"], kept["target_class_id"]) == ("RETIRED", s.classes["11"])

    config = s.client.get(f"{s.base}/academic-configs/{s.cfg}").json()["config"]
    assert s.client.post(f"{s.base}/academic-configs/{s.cfg}/activate", json={"expected_row_version": config["row_version"]}).status_code == 200
    assert s.act(s.year("Y", "2026-04-01", "2027-03-31", s.cfg), "ACTIVATE").status_code == 200
    _refused(s.add("11", "12"), "backdated")


# --- AC-15 concurrency -------------------------------------------------------

def _race(s: Rules, calls) -> list:
    gate = Barrier(len(calls))
    clients = [s.signed_in() for _ in calls]

    def run(pair):
        client, call = pair
        gate.wait()
        return call(client)

    with ThreadPoolExecutor(len(calls)) as pool:
        return list(pool.map(run, zip(clients, calls)))


def test_concurrent_identical_creations_keep_one(sessions: Sessions) -> None:
    s = Rules(sessions)
    for source, target in (("10", "11"), ("11", "12"), ("10", "12")):
        replies = _race(s, [lambda c, a=source, b=target: s.add(a, b, client=c)] * 4)
        assert sorted(r.status_code for r in replies) == [201, 409, 409, 409], [r.text for r in replies]
    assert len(s.client.get(s.url).json()["items"]) == 3


def test_concurrent_activations_cannot_close_a_cycle(sessions: Sessions) -> None:
    s = Rules(sessions)
    for first, second in (("10", "11"), ("11", "12"), ("10", "12")):
        pair = [s.draft(first, second, is_default=False), s.draft(second, first, is_default=False)]
        replies = _race(s, [lambda c, r=r: s.move(r, client=c) for r in pair])
        assert sorted(r.status_code for r in replies) == [200, 409], [r.text for r in replies]
        winner = next(r.json() for r in replies if r.status_code == 200)
        assert s.move(winner, "retire").status_code == 200
