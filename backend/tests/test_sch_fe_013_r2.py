"""SCH-FE-013-R2: DEC-PROG-001 (unspecified destination stream) and DEC-PROG-002 (class stream dependencies)."""

from __future__ import annotations

import pytest

from tests.org_support import Sessions
from tests.test_sch_fe_013_r1 import Rules, _race, _refused

pytestmark = pytest.mark.integration


# --- DEC-PROG-001 ------------------------------------------------------------

def test_an_unspecified_destination_stream_without_a_way_back_is_permitted(sessions: Sessions) -> None:
    s = Rules(sessions)
    s.active("10", "11S")
    s.active("11S", "12", stream="SCI")
    s.active("11S", "12S", stream="COM", to_stream="COM")


def test_a_stream_specific_way_back_is_refused_in_either_activation_order(sessions: Sessions) -> None:
    s = Rules(sessions)
    s.active("10", "11S")
    _refused(s.move(s.draft("11S", "10", stream="SCI")), "circular")
    s.active("11S", "12", stream="COM")
    _refused(s.move(s.draft("12", "11S")), "circular")  # 12 -> 11S, then its Commerce rule back to 12

    other = Rules(sessions)
    other.active("11S", "10", stream="SCI")
    _refused(other.move(other.draft("10", "11S")), "circular")


def test_a_general_or_longer_way_back_is_refused(sessions: Sessions) -> None:
    s = Rules(sessions)
    s.active("10", "11S")
    _refused(s.move(s.draft("11S", "10")), "circular")
    s.active("11S", "12S", stream="SCI", to_stream="SCI")
    _refused(s.move(s.draft("12S", "10", stream="SCI")), "circular")


def test_incompatible_streams_and_separate_periods_do_not_form_a_cycle(sessions: Sessions) -> None:
    s = Rules(sessions)
    s.active("10", "11S", to_stream="COM")
    s.active("11S", "10", stream="SCI")
    other = Rules(sessions)
    other.active("10", "11S", start="2020-04-01", end="2021-04-01")
    other.active("11S", "10", stream="SCI", start="2021-04-01")


def test_stay_graduation_and_same_class_stream_changes_remain_permitted(sessions: Sessions) -> None:
    s = Rules(sessions)
    s.active("10", "11S")
    s.active("11S", "11S", outcome="RETAIN", stream="SCI", is_default=False)
    s.active("11S", None, outcome="GRADUATE", stream="COM", is_default=False)
    s.active("11S", "11S", outcome="ALTERNATIVE_PATHWAY", stream="SCI", is_default=False)
    s.active("11S", "11S", outcome="ALTERNATIVE_PATHWAY", stream="COM", to_stream="SCI", is_default=False)


def test_concurrent_activations_cannot_close_a_stream_aware_cycle(sessions: Sessions) -> None:
    s = Rules(sessions)
    for plain in ("10", "11", "12"):
        pair = [s.draft(plain, "11S"), s.draft("11S", plain, stream="SCI", is_default=False)]
        replies = _race(s, [lambda c, r=r: s.move(r, client=c) for r in pair])
        assert sorted(r.status_code for r in replies) == [200, 409], [r.text for r in replies]
        winner = next(r.json() for r in replies if r.status_code == 200)
        assert s.move(winner, "retire").status_code == 200


# --- DEC-PROG-002 ------------------------------------------------------------

def _class(s: Rules, code: str) -> dict:
    detail = s.client.get(f"{s.base}/academic-configs/{s.cfg}").json()
    return next(c for c in detail["classes"] if c["id"] == s.classes[code])


def _patch(s: Rules, code: str, client=None, **changes):
    version = changes.pop("version", None) or _class(s, code)["row_version"]
    return (client or s.client).patch(
        f"{s.base}/academic-configs/{s.cfg}/classes/{s.classes[code]}", json={"expected_row_version": version, **changes}
    )


def _disable(s: Rules, code: str):
    return _patch(s, code, allows_streams=False)


@pytest.mark.parametrize(
    "code,rule",
    [
        ("11S", {"source": "11S", "target": "12", "stream": "SCI"}),
        ("11S", {"source": "10", "target": "11S", "to_stream": "SCI"}),
    ],
    ids=["source", "destination"],
)
@pytest.mark.parametrize("state", ["draft", "current", "future"])
def test_a_live_dependency_refuses_disabling_until_resolved(sessions: Sessions, code, rule, state) -> None:
    s = Rules(sessions)
    start = "2099-04-01" if state == "future" else "2025-04-01"
    saved = s.draft(rule["source"], rule["target"], stream=rule.get("stream"), to_stream=rule.get("to_stream"), start=start)
    if state != "draft":
        saved = s.move(saved).json()
        assert saved["status"] == "ACTIVE"
    refused = _disable(s, code)
    _refused(refused, saved["rule_name"])
    assert "Retire or cancel" in refused.text
    assert _class(s, code)["allows_streams"] is True
    # Other amendments are unaffected, including re-sending the current stream setting.
    assert _patch(s, code, name="Renamed", allows_streams=True).status_code == 200

    assert s.move(saved, "retire").status_code == 200
    assert _disable(s, code).status_code == 200
    [kept] = s.client.get(s.url).json()["items"]
    assert (kept["source_stream_id"], kept["target_stream_id"]) == (saved["source_stream_id"], saved["target_stream_id"])


def test_ended_rules_and_rules_without_streams_are_not_dependencies(sessions: Sessions) -> None:
    s = Rules(sessions)
    assert _disable(s, "12S").status_code == 200  # nothing depends on it
    s.active("11S", "12", stream="SCI", start="2020-04-01", end="2021-04-01")
    s.active("10", "11S")  # reaches the class without naming a stream
    s.active("11S", None, outcome="GRADUATE", is_default=False)
    assert _disable(s, "11S").status_code == 200
    assert len(s.client.get(s.url).json()["items"]) == 3


def test_another_configuration_cannot_be_used_to_change_the_class(sessions: Sessions) -> None:
    s = Rules(sessions)
    other = s.client.post(f"{s.base}/academic-configs", json={"config_code": "ALT", "name": "ALT", "effective_from": "2020-01-01"}).json()["id"]
    reply = s.client.patch(
        f"{s.base}/academic-configs/{other}/classes/{s.classes['11S']}", json={"expected_row_version": 1, "allows_streams": False}
    )
    assert reply.status_code == 404, reply.text


def test_concurrent_rule_creation_and_disabling_cannot_both_succeed(sessions: Sessions) -> None:
    s = Rules(sessions)
    for code in ("11S", "12S"):
        version = _class(s, code)["row_version"]
        for attempt in range(3):
            replies = _race(
                s,
                [
                    lambda c: s.add(code, "10", client=c, stream="SCI", start=f"20{40 + attempt}-04-01"),
                    lambda c: _patch(s, code, client=c, version=version, allows_streams=False),
                ],
            )
            created, disabled = (r.status_code for r in replies)
            assert (created, disabled) in ((201, 409), (422, 200)), [r.text for r in replies]
            if created == 201:
                assert s.move(replies[0].json(), "retire").status_code == 200
                continue
            break
        assert not (_class(s, code)["allows_streams"] is False and any(
            r["status"] in ("DRAFT", "ACTIVE") and r["source_class_id"] == s.classes[code] for r in s.client.get(s.url).json()["items"]
        ))
