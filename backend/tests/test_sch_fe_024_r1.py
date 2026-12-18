"""SCH-FE-024-R1 (RISK-SF-009): a subject group response carries its current members."""

from __future__ import annotations

import pytest
from sqlalchemy import event

from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_residual_003_remediation import Env, _actor
from tests.test_sch024_curriculum_hierarchy import Tree

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]


def groups(tree: Tree, **kw) -> dict[str, dict]:
    return {g["group_code"]: g for g in tree.env.get(f"{tree.url}/subject-groups", **kw)["items"]}


def members(group: dict) -> list[int]:
    return [i["offering_id"] for i in group["items"]]


def remove(tree: Tree, group: dict, item_id: int, status: int = 200, client=None, headers=None, base=None):
    path = f"{base or tree.env.base}{tree.url}/subject-groups/{group['id']}/items/{item_id}/retire"
    return tree.env.post(path, {}, status, client=client, headers=headers)


def version(tree: Tree, table: str, ident: int) -> int:
    return tree.row(table, ident, "row_version")


def test_members_follow_addition_removal_and_offering_retirement(sessions: Sessions) -> None:
    t = Tree(sessions, "M24")
    first, second = t.offering(), t.offering()
    g = t.group("ZG1", max_select=2)
    t.group("ZG2")
    assert g["items"] == []
    assert [x["items"] for x in groups(t).values()] == [[], []]

    # Display order wins over the order of addition.
    t.env.post(f"{t.url}/subject-groups/{g['id']}/items", {"offering_id": second["id"], "display_order": 2}, 201)
    added = t.add_item(g, first).json()
    listed = groups(t)
    assert members(listed["ZG1"]) == [first["id"], second["id"]]
    assert listed["ZG2"]["items"] == []
    assert listed["ZG1"]["items"][0] == added
    assert added["status"] == "ACTIVE" and added["group_id"] == g["id"]

    # Update returns the same membership.
    updated = t.env.cm.patch(
        f"{t.env.base}{t.url}/subject-groups/{g['id']}",
        headers=t.env.hm,
        json={"expected_row_version": version(t, "subject_group", g["id"]), "name": "Renamed"},
    ).json()
    assert members(updated) == [first["id"], second["id"]]

    remove(t, g, added["id"])
    assert members(groups(t)["ZG1"]) == [second["id"]]
    remove(t, g, added["id"], 409)  # already removed

    # A removed member can be added back; retiring the offering removes it.
    t.add_item(g, first)
    assert members(groups(t)["ZG1"]) == [first["id"], second["id"]]
    t.retire_offering(first)
    assert members(groups(t)["ZG1"]) == [second["id"]]


def test_an_active_configuration_keeps_its_minimum(sessions: Sessions) -> None:
    t = Tree(sessions, "N24")
    offering = t.offering()
    g = t.group("ZG1")
    item = t.add_item(g, offering).json()
    t.activate()
    refused = remove(t, g, item["id"], 409)
    assert "at least 1" in refused.json()["message"]
    assert members(groups(t)["ZG1"]) == [offering["id"]]


def test_a_locked_configuration_shows_members_and_refuses_removal(sessions: Sessions) -> None:
    t = Tree(sessions, "K24")
    offering = t.offering()
    g = t.group("ZG1", min_select=0)
    item = t.add_item(g, offering).json()
    sup.sql(sessions, "UPDATE school_academic_config SET is_locked_for_history = 1 WHERE id = :i", i=t.cfg["id"])
    assert members(groups(t)["ZG1"]) == [offering["id"]]
    remove(t, g, item["id"], 409)
    assert members(groups(t)["ZG1"]) == [offering["id"]]


def test_viewers_read_members_and_others_read_and_remove_nothing(sessions: Sessions) -> None:
    t = Tree(sessions, "V24")
    offering = t.offering()
    g = t.group("ZG1", min_select=0)
    item = t.add_item(g, offering).json()
    list_url = f"{t.env.base}{t.url}/subject-groups"

    _, viewer, hv = _actor(sessions, t.env.tenant, "v24_view", ("school.view", "academic.view"), t.env.s1)
    assert members(viewer.get(list_url, headers=hv).json()["items"][0]) == [offering["id"]]
    remove(t, g, item["id"], 403, client=viewer, headers=hv)

    # Another School of the same Trust, and another Trust.
    _, peer, hp = _actor(sessions, t.env.tenant, "v24_peer", ("school.view", "academic.view", "academic.manage"), t.env.s2)
    other = Env(sessions, "W24")
    for client, headers in ((peer, hp), (other.cm, other.hm)):
        seen = client.get(list_url, headers=headers)
        assert seen.status_code in (403, 404), seen.text
        assert "offering_id" not in seen.text
        removal = client.post(f"{list_url}/{g['id']}/items/{item['id']}/retire", headers=headers, json={})
        assert removal.status_code in (403, 404), removal.text
    # The same identifiers under the caller's own School do not reach this configuration.
    base = f"{t.env.org_url}/schools/{t.env.s2.id}"
    assert peer.get(f"{base}{t.url}/subject-groups", headers=hp).status_code == 404
    remove(t, g, item["id"], 404, client=peer, headers=hp, base=base)
    assert members(groups(t)["ZG1"]) == [offering["id"]]


def test_listing_reads_memberships_in_one_query(sessions: Sessions) -> None:
    t = Tree(sessions, "Q24")
    for code in ("ZG1", "ZG2", "ZG3"):
        t.add_item(t.group(code), t.offering())
    statements: list[str] = []

    def record(_conn, _cursor, statement, *_args) -> None:
        if "FROM subject_group_item" in statement:
            statements.append(statement)

    from sqlalchemy.engine import Engine

    event.listen(Engine, "before_cursor_execute", record)
    try:
        assert len(groups(t)) == 3
    finally:
        event.remove(Engine, "before_cursor_execute", record)
    assert len(statements) == 1
