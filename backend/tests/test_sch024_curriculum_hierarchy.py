"""SCH-024 / F-31: the curriculum hierarchy stays consistent on every path that can change it.

level -> class -> section, stream -> section. Offerings, subject groups and medium
assignments point into that tree; no creation, update, replacement, reactivation, copy
or activation may leave one of them contradicting it or pointing at an inactive unit.
"""

from __future__ import annotations

from datetime import timedelta

import pytest

from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_residual_003_remediation import Env, iso
from tests.business_date import business_today

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]

FUTURE = business_today() + timedelta(days=90)


class Tree:
    """A draft configuration: levels L1 and L2, streams SCI and ART, class C1 (in L1,
    with streams) and its section A (in SCI)."""

    def __init__(self, sessions: Sessions, label: str = "H24") -> None:
        self.env = env = Env(sessions, label)
        self.sessions = sessions
        self.cfg = env.config("H24CFG", FUTURE, activate=False)
        # Start from an empty tree rather than the board template's.
        self.url = url = f"/academic-configs/{self.cfg['id']}"
        self.l1 = env.post(f"{url}/levels", {"level_code": "ZL1", "name": "Level one"}, 201).json()["id"]
        self.l2 = env.post(f"{url}/levels", {"level_code": "ZL2", "name": "Level two"}, 201).json()["id"]
        self.sci = env.post(f"{url}/streams", {"stream_code": "ZSCI", "name": "Science"}, 201).json()["id"]
        self.art = env.post(f"{url}/streams", {"stream_code": "ZART", "name": "Arts"}, 201).json()["id"]
        self.c1 = env.post(
            f"{url}/classes",
            {"class_code": "ZC1", "name": "Class one", "level_id": self.l1, "allows_streams": True},
            201,
        ).json()["id"]
        self.sec = env.post(
            f"{url}/sections",
            {"class_id": self.c1, "section_code": "A", "name": "A", "stream_id": self.sci},
            201,
        ).json()["id"]
        self._subjects = 0

    def subject(self) -> int:
        self._subjects += 1
        body = {"subject_code": f"ZS{self._subjects}", "name": f"Subject {self._subjects}", "category": "CORE"}
        return self.env.post("/subjects", body, 201).json()["id"]

    def offering(self, **target) -> dict:
        body = {"subject_id": self.subject(), **target}
        return self.env.post(f"{self.url}/curriculum-offerings", body, 201).json()

    def group(self, code: str = "ZG1", **target) -> dict:
        return self.env.post(f"{self.url}/subject-groups", {"group_code": code, "name": code, **target}, 201).json()

    def add_item(self, group: dict, offering: dict, status: int = 201):
        return self.env.post(
            f"{self.url}/subject-groups/{group['id']}/items", {"offering_id": offering["id"]}, status
        )

    def row(self, table: str, ident: int, column: str):
        return sup.sql(self.sessions, f"SELECT {column} FROM {table} WHERE id = :i", i=ident)[0][0]

    def patch(self, kind: str, ident: int, **changes):
        table = {"levels": "academic_level", "classes": "academic_class",
                 "sections": "academic_section", "streams": "academic_stream"}[kind]
        body = {"expected_row_version": self.row(table, ident, "row_version"), **changes}
        return self.env.cm.patch(f"{self.env.base}{self.url}/{kind}/{ident}", headers=self.env.hm, json=body)

    def refused(self, kind: str, ident: int, column: str, **changes) -> None:
        table = {"levels": "academic_level", "classes": "academic_class",
                 "sections": "academic_section", "streams": "academic_stream"}[kind]
        before = self.row(table, ident, column)
        response = self.patch(kind, ident, **changes)
        assert response.status_code == 409, f"{kind} {changes}: {response.status_code} {response.text}"
        assert self.row(table, ident, column) == before

    def retire_offering(self, offering: dict) -> None:
        version = self.row("curriculum_offering", offering["id"], "row_version")
        self.env.post(
            f"{self.url}/curriculum-offerings/{offering['id']}/retire", {"expected_row_version": version}, 200
        )

    def activate(self, status: int = 200):
        version = self.row("school_academic_config", self.cfg["id"], "row_version")
        return self.env.post(f"{self.url}/activate", {"expected_row_version": version}, status)


# -- replacement: changing the tree under existing curriculum --------------------


@pytest.mark.parametrize("pin", ["level+class", "level+section"])
def test_a_class_cannot_move_level_under_an_offering_that_names_the_old_level(
    sessions: Sessions, pin: str
) -> None:
    t = Tree(sessions)
    target = {"level_id": t.l1, "class_id": t.c1} if pin == "level+class" else {"level_id": t.l1, "section_id": t.sec}
    offering = t.offering(**target)
    t.refused("classes", t.c1, "level_id", level_id=t.l2)
    t.refused("classes", t.c1, "level_id", level_id=None)
    t.retire_offering(offering)  # the legitimate correction
    assert t.patch("classes", t.c1, level_id=t.l2).status_code == 200


def test_a_class_cannot_move_level_under_a_grouped_level_offering(sessions: Sessions) -> None:
    t = Tree(sessions)
    offering = t.offering(level_id=t.l1)
    t.add_item(t.group(class_id=t.c1), offering)
    t.refused("classes", t.c1, "level_id", level_id=t.l2)


@pytest.mark.parametrize("via", ["offering", "group"])
def test_a_section_cannot_change_stream_under_curriculum_that_names_it(sessions: Sessions, via: str) -> None:
    t = Tree(sessions)
    if via == "offering":
        t.offering(stream_id=t.sci, section_id=t.sec)
    else:
        t.add_item(t.group(class_id=t.c1, stream_id=t.sci), t.offering(section_id=t.sec))
    t.refused("sections", t.sec, "stream_id", stream_id=t.art)


@pytest.mark.parametrize("via", ["offering", "group"])
def test_streams_cannot_be_disabled_under_streamed_curriculum(sessions: Sessions, via: str) -> None:
    t = Tree(sessions)
    env = t.env
    bare = env.post(f"{t.url}/classes", {"class_code": "ZC2", "name": "Two", "allows_streams": True}, 201).json()["id"]
    if via == "offering":
        t.offering(class_id=bare, stream_id=t.sci)
    else:
        t.group(class_id=bare, stream_id=t.sci)
    t.refused("classes", bare, "allows_streams", allows_streams=False)


@pytest.mark.parametrize("unit", ["levels", "classes", "sections", "streams"])
def test_a_unit_used_by_active_curriculum_cannot_be_deactivated(sessions: Sessions, unit: str) -> None:
    t = Tree(sessions)
    target = {"levels": {"level_id": t.l1}, "classes": {"class_id": t.c1},
              "sections": {"section_id": t.sec}, "streams": {"stream_id": t.sci}}[unit]
    ident = {"levels": t.l1, "classes": t.c1, "sections": t.sec, "streams": t.sci}[unit]
    offering = t.offering(**target)
    t.refused(unit, ident, "status", status="INACTIVE")
    t.retire_offering(offering)
    assert t.patch(unit, ident, status="INACTIVE").status_code == 200


def test_a_class_cannot_be_deactivated_under_a_section_offering_group_or_medium(sessions: Sessions) -> None:
    t = Tree(sessions)
    medium = t.env.post("/teaching-mediums", {"medium_code": "ZEN", "name": "English"}, 201).json()
    t.env.post(f"{t.url}/medium-assignments",
               {"medium_id": medium["id"], "target_kind": "SECTION", "section_id": t.sec}, 201)
    t.refused("classes", t.c1, "status", status="INACTIVE")  # through the medium's section
    t.refused("sections", t.sec, "status", status="INACTIVE")


# -- creation and reactivation -----------------------------------------------


def test_nothing_new_can_target_an_inactive_unit(sessions: Sessions) -> None:
    t = Tree(sessions)
    env = t.env
    old = t.offering(class_id=t.c1)
    t.retire_offering(old)
    assert t.patch("sections", t.sec, status="INACTIVE").status_code == 200
    assert t.patch("classes", t.c1, status="INACTIVE").status_code == 200
    assert t.patch("streams", t.art, status="INACTIVE").status_code == 200
    assert t.patch("levels", t.l2, status="INACTIVE").status_code == 200
    medium = env.post("/teaching-mediums", {"medium_code": "ZEN", "name": "English"}, 201).json()
    subject = t.subject()
    offerings = f"{t.url}/curriculum-offerings"
    for target in ({"class_id": t.c1}, {"section_id": t.sec}, {"stream_id": t.art}, {"level_id": t.l2}):
        env.post(offerings, {"subject_id": subject, **target}, 409)
    env.post(offerings, {"subject_id": old["subject_id"], "class_id": t.c1}, 409)  # reactivation
    env.post(f"{t.url}/subject-groups", {"group_code": "ZG9", "name": "g", "class_id": t.c1}, 409)
    env.post(f"{t.url}/subject-groups", {"group_code": "ZG8", "name": "g", "stream_id": t.art}, 409)
    env.post(f"{t.url}/medium-assignments",
             {"medium_id": medium["id"], "target_kind": "SECTION", "section_id": t.sec}, 409)
    assert sup.sql(sessions, "SELECT COUNT(*) FROM curriculum_offering WHERE config_id = :c AND status = 'ACTIVE'",
                   c=t.cfg["id"])[0][0] == 0


# -- activation and copying -----------------------------------------------


@pytest.mark.parametrize(
    "corruption",
    [
        "UPDATE academic_class SET level_id = :l2 WHERE id = :c1",
        "UPDATE academic_section SET stream_id = :art WHERE id = :sec",
        "UPDATE academic_class SET status = 'INACTIVE' WHERE id = :c1",
    ],
)
def test_activation_refuses_a_contradictory_hierarchy(sessions: Sessions, corruption: str) -> None:
    """Records written before these checks existed must not become the live curriculum."""
    t = Tree(sessions)
    offering = t.offering(level_id=t.l1, class_id=t.c1, stream_id=t.sci, section_id=t.sec)
    sup.sql(sessions, corruption, **{k: v for k, v in
            {"l2": t.l2, "c1": t.c1, "art": t.art, "sec": t.sec}.items() if f":{k}" in corruption})
    t.activate(409)
    assert t.row("school_academic_config", t.cfg["id"], "status") == "DRAFT"
    t.retire_offering(offering)
    t.activate()


def test_a_copied_configuration_keeps_the_hierarchy_and_can_be_activated(sessions: Sessions) -> None:
    t = Tree(sessions)
    offering = t.offering(level_id=t.l1, class_id=t.c1, stream_id=t.sci, section_id=t.sec)
    t.add_item(t.group(class_id=t.c1, stream_id=t.sci), offering)
    copy = t.env.post(
        "/academic-configs",
        {"config_code": "H24COPY", "name": "copy", "effective_from": iso(FUTURE + timedelta(days=400)),
         "source_config_id": t.cfg["id"]},
        201,
    ).json()
    rows = sup.sql(
        sessions,
        "SELECT l.config_id, c.config_id, s.config_id, st.config_id, c.level_id = o.level_id,"
        " s.class_id = o.class_id, s.stream_id = o.stream_id, g.class_id = o.class_id"
        " FROM curriculum_offering o"
        " JOIN academic_level l ON l.id = o.level_id JOIN academic_class c ON c.id = o.class_id"
        " JOIN academic_section s ON s.id = o.section_id JOIN academic_stream st ON st.id = o.stream_id"
        " JOIN subject_group_item i ON i.offering_id = o.id JOIN subject_group g ON g.id = i.group_id"
        " WHERE o.config_id = :c",
        c=copy["id"],
    )
    assert [tuple(r) for r in rows] == [(copy["id"],) * 4 + (1, 1, 1, 1)]
    version = t.row("school_academic_config", copy["id"], "row_version")
    t.env.post(f"/academic-configs/{copy['id']}/activate", {"expected_row_version": version}, 200)
