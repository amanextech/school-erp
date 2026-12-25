"""TRUST-018: Trust-wide master configuration and templates (Database and Backend).

Covers Trust-owned template lifecycle and immutability, copies of product templates and School snapshots,
adoption preview and atomic copy-on-adoption into School-owned masters, conflicts, independence of adopted
configurations, authorization and Trust isolation, adoption history, concurrency and the database guards.
"""

from __future__ import annotations

import copy
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_residual_002_governance_documents import _client, _ws
from tests.test_residual_003_remediation import iso
from tests.business_date import business_today

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]

TODAY = business_today()
VIEW, MANAGE = "trust_template.view", "trust_template.manage"

RICH = {
    "departments": [
        {"department_code": "GEN", "name": "General"},
        {"department_code": "SCI", "name": "Sciences"},
    ],
    "streams": [{"stream_code": "SCIENCE", "name": "Science", "department_code": "SCI"}],
    "levels": [
        {"level_code": "MID", "name": "Middle"},
        {"level_code": "SEC", "name": "Secondary", "parent_level_code": "MID"},
    ],
    "classes": [
        {"class_code": "C6", "name": "Class 6", "level_code": "MID", "sections": [{"section_code": "A", "name": "A"}]},
        {"class_code": "C9", "name": "Class 9", "level_code": "SEC", "sections": [{"section_code": "A", "name": "A", "capacity": 40}]},
        {"class_code": "C10", "name": "Class 10", "level_code": "SEC", "allows_streams": True,
         "sections": [{"section_code": "A", "name": "A", "stream_code": "SCIENCE"}]},
    ],
    "mediums": [{"medium_code": "ENG", "name": "English"}, {"medium_code": "HIN", "name": "Hindi"}],
    "subjects": [
        {"subject_code": "MATH", "name": "Mathematics", "category": "CORE", "department_code": "GEN"},
        {"subject_code": "ENGL", "name": "English", "category": "LANGUAGE"},
        {"subject_code": "PHY", "name": "Physics", "category": "ELECTIVE", "department_code": "SCI"},
    ],
    "medium_assignments": [
        {"medium_code": "ENG", "target_kind": "CONFIG"},
        {"medium_code": "HIN", "target_kind": "CLASS", "class_code": "C6", "is_primary": False},
    ],
    "offerings": [
        {"ref": "O1", "subject_code": "MATH", "class_code": "C9"},
        {"ref": "O2", "subject_code": "ENGL", "level_code": "SEC"},
        {"ref": "O3", "subject_code": "PHY", "class_code": "C10", "stream_code": "SCIENCE", "offering_type": "ELECTIVE"},
    ],
    "groups": [
        {"group_code": "ELEC", "name": "Electives", "group_kind": "ELECTIVE_GROUP", "class_code": "C10",
         "stream_code": "SCIENCE", "min_select": 1, "max_select": 1, "items": ["O3"]},
    ],
}
MASTER_TABLES = (
    "academic_department", "teaching_medium", "academic_subject", "school_academic_config", "academic_stream",
    "academic_level", "academic_class", "academic_section", "academic_medium_assignment", "curriculum_offering",
    "subject_group", "subject_group_item",
)
UNTOUCHED = ("school_setting", "policy_version", "approval_policy_rule", "school_working_pattern", "school_shift")


class Env:
    def __init__(self, sessions: Sessions, label: str) -> None:
        self.sessions = sessions
        self.label = label
        self.tenant = sup.make_tenant(sessions, label)
        self.org = self.tenant.organization.id
        self.s1, self.s2 = (s.id for s in self.tenant.schools)
        self.base = f"/api/v1/organizations/{self.org}"
        self.admin = _client(sessions, self.tenant.admin.user_id, f"{label}-admin")
        self.ht = _ws(self.admin, self.org)
        self.hs1 = _ws(self.admin, self.org, self.s1)
        self.hs2 = _ws(self.admin, self.org, self.s2)

    def actor(self, name: str, perms, school=None):
        person = sup.make_person(self.sessions, self.tenant, f"{self.label}_{name}".lower())
        role = sup.make_role(self.sessions, self.tenant, f"{self.label}_{name}_r".lower(), perms)
        school_obj = next((s for s in self.tenant.schools if s.id == school), None) if school else None
        sup.give(self.sessions, self.tenant.context, person, role, school_obj)
        client = _client(self.sessions, person.user_id, f"{self.label}-{name}")
        return client, _ws(client, self.org, school)

    def t(self, method, path="", body=None, status=None, client=None, headers=None, params=None):
        r = (client or self.admin).request(
            method, f"{self.base}/trust-templates{path}", headers=headers or self.ht, json=body, params=params
        )
        if status is not None:
            assert r.status_code == status, f"{method} {path}: {r.status_code} {r.text[:400]}"
        return r

    def s(self, school: int, method, path, body=None, status=None, client=None, headers=None, params=None):
        r = (client or self.admin).request(
            method, f"{self.base}/schools/{school}/trust-templates{path}",
            headers=headers or (self.hs1 if school == self.s1 else self.hs2), json=body, params=params,
        )
        if status is not None:
            assert r.status_code == status, f"{method} {path}: {r.status_code} {r.text[:400]}"
        return r

    def create(self, code="CUSTOM1", structure=None, status=201, **extra):
        body = {"template_code": code, "name": f"Template {code}", "structure": copy.deepcopy(structure if structure is not None else RICH)} | extra
        r = self.t("POST", "", body, status)
        return r.json() if status < 300 else r

    def published(self, code="CUSTOM1", structure=None):
        made = self.create(code, structure)
        tid, v = made["template"]["id"], made["versions"][0]
        pub = self.t("POST", f"/{tid}/versions/{v['id']}/publish", {"expected_row_version": v["row_version"]}, 200).json()
        return tid, pub

    def adopt_body(self, version_id, code="ADOPTED", **extra):
        return {"template_version_id": version_id, "config_code": code, "name": f"Config {code}",
                "effective_from": iso(TODAY), **extra}

    def counts(self, school: int | None = None, tables=MASTER_TABLES) -> dict[str, int]:
        out = {}
        for table in tables:
            where = f" WHERE school_id = {school}" if school and table not in UNTOUCHED[:2] else ""
            out[table] = sup.sql(self.sessions, f"SELECT COUNT(*) FROM {table}{where}")[0][0]
        return out


# ── AC-01 / AC-02 / AC-03 / AC-10: lifecycle, copies and immutability ────────────────────────


def test_template_lifecycle_copies_and_immutability(sessions: Sessions) -> None:
    e = Env(sessions, "T18A")
    product = e.t("GET", "/product-templates", status=200).json()["items"]
    assert product and all(p["version_id"] for p in product)
    with sessions() as db:
        before = db.execute(text("SELECT t.id, t.name, t.status, v.structure_json FROM academic_template t JOIN academic_template_version v "
                                 "ON v.template_id = t.id WHERE t.organization_id IS NULL ORDER BY v.id")).all()

    # A copy of a product template is an independent Trust-owned draft.
    copy_ = e.t("POST", "", {"template_code": "OUR_CBSE", "name": "Our CBSE", "source_kind": "PRODUCT_COPY",
                             "product_version_id": product[0]["version_id"]}, 201).json()
    ver = copy_["versions"][0]
    assert ver["lifecycle"] == "DRAFT" and ver["origin_kind"] == "PRODUCT_COPY" and ver["origin_version_id"] == product[0]["version_id"]
    assert copy_["template"]["organization_id"] == e.org and copy_["template"]["board_id"] == product[0]["board_id"]
    e.t("POST", "", {"template_code": "BAD", "name": "x", "source_kind": "PRODUCT_COPY", "product_version_id": 999999}, 404)
    e.t("POST", "", {"template_code": "BAD", "name": "x", "source_kind": "NOPE"}, 422)
    e.create("our_cbse", status=409)  # code unique in the Trust (case-insensitive)
    with sessions() as db:
        assert db.execute(text("SELECT t.id, t.name, t.status, v.structure_json FROM academic_template t JOIN academic_template_version v "
                               "ON v.template_id = t.id WHERE t.organization_id IS NULL ORDER BY v.id")).all() == before

    # Drafts are editable; a draft cannot be adopted; publishing makes it immutable.
    tid = copy_["template"]["id"]
    draft = e.t("PATCH", f"/{tid}/versions/{ver['id']}", {"expected_row_version": ver["row_version"], "change_note": "tuned",
                                                           "structure": {**e.t("GET", f"/{tid}/versions/{ver['id']}").json()["structure"], "mediums": [{"medium_code": "ENG", "name": "English"}]}}, 200).json()
    assert draft["change_note"] == "tuned" and draft["structure"]["mediums"][0]["medium_code"] == "ENG"
    e.t("PATCH", f"/{tid}/versions/{ver['id']}", {"expected_row_version": ver["row_version"], "change_note": "stale"}, 409)
    e.t("PATCH", f"/{tid}/versions/{ver['id']}", {"expected_row_version": draft["row_version"], "structure": {"settings": {"a": 1}}}, 422)
    e.s(e.s1, "POST", "/preview", e.adopt_body(ver["id"]), 409)  # a draft is not adoptable
    e.s(e.s1, "POST", "/adopt", e.adopt_body(ver["id"]), 409)
    tmp, pub = e.published("PUB1")
    assert pub["lifecycle"] == "PUBLISHED" and pub["published_at"] and pub["published_by_user_id"] == e.tenant.admin.user_id
    e.t("PATCH", f"/{tmp}/versions/{pub['id']}", {"expected_row_version": pub["row_version"], "change_note": "x"}, 409)
    e.t("POST", f"/{tmp}/versions/{pub['id']}/publish", {"expected_row_version": pub["row_version"]}, 409)
    with pytest.raises(DBAPIError):  # the database refuses it as well
        with sessions() as db, db.begin():
            db.execute(text("UPDATE academic_template_version SET structure_json = '{}' WHERE id = :v"), {"v": pub["id"]})
    with pytest.raises(DBAPIError):
        with sessions() as db, db.begin():
            db.execute(text("UPDATE academic_template_version SET status = 'DRAFT' WHERE id = :v"), {"v": pub["id"]})

    # A new version is a new draft copied from a published one; the published one is untouched.
    nd = e.t("POST", f"/{tmp}/versions", {"from_version_id": pub["id"], "change_note": "More"}, 201).json()
    assert nd["version_number"] == 2 and nd["lifecycle"] == "DRAFT" and nd["origin_kind"] == "VERSION_COPY" and nd["structure"] == pub["structure"]
    e.t("POST", f"/{tmp}/versions", {"from_version_id": pub["id"]}, 409)  # one draft at a time
    e.t("POST", f"/{tmp}/versions", {"from_version_id": nd["id"]}, 409)
    v2 = e.t("POST", f"/{tmp}/versions/{nd['id']}/publish", {"expected_row_version": nd["row_version"]}, 200).json()
    detail = e.t("GET", f"/{tmp}").json()
    assert [v["lifecycle"] for v in detail["versions"]] == ["PUBLISHED", "PUBLISHED"] and v2["version_number"] == 2
    assert e.t("GET", f"/{tmp}/versions/{pub['id']}").json()["structure"] == pub["structure"]
    empty = e.create("EMPTY", {})
    e.t("POST", f"/{empty['template']['id']}/versions/{empty['versions'][0]['id']}/publish", {"expected_row_version": 1}, 422)
    bad = e.create("INCOMPLETE", {"classes": [{"class_code": "X", "name": "X", "level_code": "NOPE"}]}, status=422)

    # Metadata, listing and retirement: retired templates cannot be adopted, and nothing is deleted.
    info = e.t("PATCH", f"/{tmp}", {"expected_row_version": detail["template"]["row_version"], "name": "Renamed", "description": "d"}, 200).json()
    assert info["name"] == "Renamed"
    listing = e.t("GET", "", params={"q": "PUB"}).json()
    assert listing["total"] == 1 and listing["items"][0]["latest_published_version_number"] == 2 and listing["items"][0]["has_draft"] is False
    adopted = e.s(e.s1, "POST", "/adopt", e.adopt_body(pub["id"], "KEEP"), 201).json()
    e.t("POST", f"/{tmp}/retire", {"expected_row_version": info["row_version"]}, 422)
    gone = e.t("POST", f"/{tmp}/retire", {"expected_row_version": info["row_version"], "reason": "Superseded by board changes"}, 200).json()
    assert gone["status"] == "RETIRED"
    e.s(e.s1, "POST", "/adopt", e.adopt_body(v2["id"], "AFTER"), 409)
    e.s(e.s1, "POST", "/preview", e.adopt_body(pub["id"], "AFTER"), 409)
    e.t("POST", f"/{tmp}/retire", {"expected_row_version": gone["row_version"], "reason": "again"}, 409)
    e.t("PATCH", f"/{tmp}", {"expected_row_version": gone["row_version"], "name": "x"}, 409)
    assert e.t("GET", "", params={"status": "RETIRED"}).json()["total"] == 1
    assert {i["id"] for i in e.t("GET", "", params={"status": "ACTIVE"}).json()["items"]}.isdisjoint({tmp})
    assert all(i["template_id"] != tmp for i in e.s(e.s1, "GET", "").json()["items"])  # not offered for adoption any more
    hist = e.t("GET", "/adoptions", params={"template_id": tmp}).json()
    assert hist["total"] == 1 and hist["items"][0]["config_id"] == adopted["config_id"]  # history survives retirement


# ── AC-04 / AC-05 / AC-06 / AC-11 / AC-15: adoption, snapshot and history ────────────────────


def test_preview_adoption_snapshot_and_history(sessions: Sessions) -> None:
    e = Env(sessions, "T18B")
    tid, pub = e.published("RICH")
    before = e.counts(e.s1)
    plan = e.s(e.s1, "POST", "/preview", e.adopt_body(pub["id"]), 200).json()
    assert plan["can_adopt"] and plan["conflicts"] == [] and plan["origin"] == "TRUST" and plan["next_config_version"] == 1
    assert plan["will_create"]["subjects"] == 3 and plan["will_create"]["classes"] == 3
    assert plan["will_create"]["sections"] == 3 and plan["will_create"]["curriculum_offerings"] == 3 and plan["will_create"]["subject_groups"] == 1
    assert e.counts(e.s1) == before  # a preview writes nothing

    result = e.s(e.s1, "POST", "/adopt", e.adopt_body(pub["id"]), 201).json()
    assert result["source_template_version_id"] == pub["id"] and result["version_number"] == 1 and result["status"] == "DRAFT"
    assert result["created"]["subjects"] == 3 and result["created"]["curriculum_offerings"] == 3
    cfg = result["config_id"]
    q = lambda sql: sup.sql(sessions, sql, c=cfg, s=e.s1)
    assert q("SELECT COUNT(*) FROM academic_class WHERE config_id=:c AND school_id=:s")[0][0] == 3
    assert q("SELECT COUNT(*) FROM academic_section WHERE config_id=:c AND school_id=:s")[0][0] == 3
    # Subjects are School-owned masters; offerings and groups point at records of this School and configuration.
    subjects = {r[0]: r for r in q("SELECT subject_code, school_id, department_id, status FROM academic_subject WHERE school_id=:s")}
    assert set(subjects) == {"MATH", "ENGL", "PHY"} and subjects["MATH"][2] is not None and subjects["ENGL"][2] is None
    rows = q("SELECT o.subject_code_snapshot, c.config_id, c.school_id, st.stream_code FROM curriculum_offering o "
             "LEFT JOIN academic_class c ON c.id = o.class_id LEFT JOIN academic_stream st ON st.id = o.stream_id "
             "WHERE o.config_id=:c AND o.school_id=:s")
    assert {r[0] for r in rows} == {"MATH", "ENGL", "PHY"} and all(r[1] in (None, cfg) and r[2] in (None, e.s1) for r in rows)
    assert q("SELECT COUNT(*) FROM subject_group_item WHERE config_id=:c AND school_id=:s")[0][0] == 1
    assert q("SELECT COUNT(*) FROM academic_medium_assignment WHERE config_id=:c AND school_id=:s")[0][0] == 2
    assert q("SELECT COUNT(*) FROM academic_level WHERE parent_level_id IS NOT NULL AND config_id=:c")[0][0] == 1
    assert e.s2 not in {r[0] for r in sup.sql(sessions, "SELECT DISTINCT school_id FROM curriculum_offering")}  # nothing leaked to School 2
    prev2 = e.s(e.s1, "POST", "/preview", e.adopt_body(pub["id"]), 200).json()  # same masters now exist unchanged: reused
    assert prev2["can_adopt"] and prev2["will_reuse"]["subjects"] == 3 and prev2["will_create"]["subjects"] == 0 and prev2["next_config_version"] == 2

    # History: source template and version, target School and configuration, actor and date.
    h = e.t("GET", "/adoptions", params={"template_id": tid}).json()
    assert h["total"] == 1
    rec = h["items"][0]
    assert (rec["template_id"], rec["template_version_id"], rec["school_id"], rec["config_id"]) == (tid, pub["id"], e.s1, cfg)
    assert rec["adopted_by_user_id"] == e.tenant.admin.user_id and rec["adopted_at"] and rec["outcome"] == "ADOPTED"
    assert rec["template_origin"] == "TRUST" and rec["template_version_number"] == 1
    assert e.s(e.s1, "GET", "/adoptions").json()["total"] == 1 and e.s(e.s2, "GET", "/adoptions").json()["total"] == 0
    assert e.t("GET", "/adoptions", params={"school_id": e.s2}).json()["total"] == 0

    # Snapshot of the School configuration: code-only, independent, source untouched.
    src_before = e.counts(e.s1)
    snap = e.t("POST", "", {"template_code": "SNAP", "name": "From school", "source_kind": "SCHOOL_SNAPSHOT",
                            "school_id": e.s1, "config_id": cfg}, 201).json()
    assert e.counts(e.s1) == src_before and snap["versions"][0]["origin_kind"] == "SCHOOL_SNAPSHOT"
    sv = e.t("GET", f"/{snap['template']['id']}/versions/{snap['versions'][0]['id']}").json()
    assert sv["validation_errors"] == []
    content = str(sv["structure"])
    assert {s["subject_code"] for s in sv["structure"]["subjects"]} == {"MATH", "ENGL", "PHY"} and len(sv["structure"]["groups"]) == 1
    assert "school_id" not in content and "organization_id" not in content and "config_id" not in content
    pub_snap = e.t("POST", f"/{snap['template']['id']}/versions/{sv['id']}/publish", {"expected_row_version": sv["row_version"]}, 200).json()
    e.s(e.s2, "POST", "/adopt", e.adopt_body(pub_snap["id"], "FROMSNAP"), 201)  # round trip into School 2
    assert sup.sql(sessions, "SELECT COUNT(*) FROM academic_subject WHERE school_id=:s", s=e.s2)[0][0] == 3
    e.t("POST", "", {"template_code": "SNAP2", "name": "x", "source_kind": "SCHOOL_SNAPSHOT", "school_id": e.s1, "config_id": 999999}, 404)
    e.t("POST", "", {"template_code": "SNAP3", "name": "x", "source_kind": "SCHOOL_SNAPSHOT"}, 422)
    rival = Env(sessions, "T18B2")
    foreign = rival.admin.post(f"{rival.base}/schools/{rival.s1}/trust-templates/adopt", headers=rival.hs1,
                               json=rival.adopt_body(e.t("GET", "/product-templates").json()["items"][0]["version_id"], "RIVALCFG"))
    assert foreign.status_code == 201, foreign.text
    other = e.t("POST", "", {"template_code": "SNAP4", "name": "x", "source_kind": "SCHOOL_SNAPSHOT", "school_id": rival.s1,
                             "config_id": foreign.json()["config_id"]})
    assert other.status_code in (403, 404), other.text  # another Trust's School is never read


def _flat(value):
    if isinstance(value, dict):
        for v in value.values():
            yield from _flat(v)
    elif isinstance(value, list):
        for v in value:
            yield from _flat(v)
    else:
        yield value


# ── AC-07: conflicts and locks refuse without partial changes ────────────────────────────────


def test_conflicts_refuse_adoption_without_partial_changes(sessions: Sessions) -> None:
    e = Env(sessions, "T18C")
    _, pub = e.published("RICH")
    # School 2 already has a different subject under the same code, and a retired department.
    sup.sql(sessions, "INSERT INTO academic_subject (organization_id, school_id, subject_code, name, category, status, row_version) "
                      "VALUES (:o, :s, 'MATH', 'Maths (local)', 'CORE', 'ACTIVE', 1)", o=e.org, s=e.s2)
    sup.sql(sessions, "INSERT INTO academic_department (organization_id, school_id, department_code, name, display_order, status, row_version) "
                      "VALUES (:o, :s, 'SCI', 'Science', 1, 'INACTIVE', 1)", o=e.org, s=e.s2)
    before = e.counts()
    plan = e.s(e.s2, "POST", "/preview", e.adopt_body(pub["id"]), 200).json()
    kinds = {(c["kind"], c["code"], c["reason"]) for c in plan["conflicts"]}
    assert not plan["can_adopt"] and ("SUBJECT", "MATH", "EXISTS_DIFFERENT") in kinds and ("DEPARTMENT", "SCI", "EXISTS_INACTIVE") in kinds
    r = e.s(e.s2, "POST", "/adopt", e.adopt_body(pub["id"]), 409)
    assert "MATH" in r.json()["message"]
    assert e.counts() == before  # nothing created anywhere, no configuration, no master

    # A retired subject blocks as well; an unrelated School is unaffected.
    sup.sql(sessions, "UPDATE academic_subject SET name='Mathematics', status='RETIRED' WHERE school_id=:s", s=e.s2)
    assert any(c["reason"] == "EXISTS_NOT_ACTIVE" for c in e.s(e.s2, "POST", "/preview", e.adopt_body(pub["id"]), 200).json()["conflicts"])
    e.s(e.s1, "POST", "/adopt", e.adopt_body(pub["id"]), 201)

    # An active, locked configuration of the same lineage is never overwritten; activation over it is refused.
    cfg = sup.sql(sessions, "SELECT id FROM school_academic_config WHERE school_id=:s", s=e.s1)[0][0]
    sup.sql(sessions, "UPDATE school_academic_config SET status='ACTIVE', activated_at=UTC_TIMESTAMP(6), is_locked_for_history=1 WHERE id=:c", c=cfg)
    snapshot = sup.sql(sessions, "SELECT status, is_locked_for_history, name, row_version FROM school_academic_config WHERE id=:c", c=cfg)
    over = e.s(e.s1, "POST", "/preview", e.adopt_body(pub["id"], "ADOPTED", activate=True), 200).json()
    assert any(c["reason"] == "ACTIVE_OVERLAP_LOCKED" for c in over["conflicts"])
    counts = e.counts(e.s1)
    e.s(e.s1, "POST", "/adopt", e.adopt_body(pub["id"], "ADOPTED", activate=True), 409)
    assert e.counts(e.s1) == counts
    assert sup.sql(sessions, "SELECT status, is_locked_for_history, name, row_version FROM school_academic_config WHERE id=:c", c=cfg) == snapshot
    ok = e.s(e.s1, "POST", "/adopt", e.adopt_body(pub["id"], "ADOPTED"), 201).json()  # a new draft version is fine
    assert ok["version_number"] == 2


# ── AC-08 / AC-09 / AC-12: independence of adopted configurations and untouched policy ───────


def test_adopted_configurations_are_independent_and_policy_is_untouched(sessions: Sessions) -> None:
    e = Env(sessions, "T18D")
    tid, v1 = e.published("RICH")
    untouched = e.counts(None, UNTOUCHED)
    a1 = e.s(e.s1, "POST", "/adopt", e.adopt_body(v1["id"], "STD"), 201).json()
    a2 = e.s(e.s2, "POST", "/adopt", e.adopt_body(v1["id"], "STD"), 201).json()
    assert e.counts(None, UNTOUCHED) == untouched  # no settings, policies, working patterns or shifts

    def class_names(school: int, cfg: int) -> list[str]:
        return [r[0] for r in sup.sql(sessions, "SELECT name FROM academic_class WHERE school_id=:s AND config_id=:c ORDER BY class_code", s=school, c=cfg)]

    # School 1 customizes its copy under the ordinary rules; nothing else moves.
    row = sup.sql(sessions, "SELECT id, row_version FROM academic_class WHERE school_id=:s AND config_id=:c AND class_code='C9'", s=e.s1, c=a1["config_id"])[0]
    r = e.admin.patch(f"{e.base}/schools/{e.s1}/academic-configs/{a1['config_id']}/classes/{row[0]}", headers=e.hs1,
                      json={"expected_row_version": row[1], "name": "Grade Nine"})
    assert r.status_code == 200, r.text
    assert "Grade Nine" in class_names(e.s1, a1["config_id"]) and "Grade Nine" not in class_names(e.s2, a2["config_id"])
    assert e.t("GET", f"/{tid}/versions/{v1['id']}").json()["structure"] == v1["structure"]  # the template is unchanged

    # A later version updates no School; each School keeps its own provenance.
    nd = e.t("POST", f"/{tid}/versions", {"from_version_id": v1["id"]}, 201).json()
    edited = copy.deepcopy(nd["structure"])
    edited["classes"][0]["name"] = "Class Six (v2)"
    e.t("PATCH", f"/{tid}/versions/{nd['id']}", {"expected_row_version": nd["row_version"], "structure": edited}, 200)
    v2 = e.t("POST", f"/{tid}/versions/{nd['id']}/publish", {"expected_row_version": nd["row_version"] + 1}, 200).json()
    assert "Class Six (v2)" not in class_names(e.s1, a1["config_id"]) + class_names(e.s2, a2["config_id"])
    assert {r[0] for r in sup.sql(sessions, "SELECT source_template_version_id FROM school_academic_config WHERE school_id IN (:a,:b)", a=e.s1, b=e.s2)} == {v1["id"]}
    a3 = e.s(e.s2, "POST", "/adopt", e.adopt_body(v2["id"], "STD"), 201).json()  # explicit adoption only
    assert a3["version_number"] == 2 and "Class Six (v2)" in class_names(e.s2, a3["config_id"]) and "Class Six (v2)" not in class_names(e.s2, a2["config_id"])
    versions = e.t("GET", "/adoptions", params={"template_id": tid}).json()
    assert {(i["school_id"], i["template_version_number"]) for i in versions["items"]} == {(e.s1, 1), (e.s2, 1), (e.s2, 2)}

    # Authoritative configuration cannot hide inside template JSON.
    for key in ("settings", "policies", "working_patterns", "shifts", "calendar"):
        e.create(f"NO_{key}".upper(), {**RICH, key: [{"x": 1}]}, status=422)
    e.create("UNKNOWN", {"mystery": []}, status=422)
    for bad in ({"subjects": [{"subject_code": "A", "name": "A", "category": "NOPE"}]},
                {"offerings": [{"ref": "O1", "subject_code": "MISSING"}]},
                {"levels": [{"level_code": "B", "name": "B", "parent_level_code": "A"}]},
                {"classes": [{"class_code": "C", "name": "C", "level_code": "L", "sections": []}]},
                {"medium_assignments": [{"medium_code": "X", "target_kind": "CONFIG"}]}):
        e.create("BAD", bad, status=422)
    e.create("DUPS", {"departments": [{"department_code": "A", "name": "A"}, {"department_code": "a", "name": "B"}]}, status=422)
    # A draft may hold content that is still incomplete, but publishing re-validates it.
    wip = e.create("WIP", RICH)
    wip_id, wip_ver = wip["template"]["id"], wip["versions"][0]
    incomplete = {**RICH, "offerings": [{"ref": "O1", "subject_code": "NOT_LISTED"}], "groups": []}
    saved = e.t("PATCH", f"/{wip_id}/versions/{wip_ver['id']}", {"expected_row_version": 1, "structure": incomplete}, 200).json()
    assert saved["validation_errors"]
    e.t("POST", f"/{wip_id}/versions/{wip_ver['id']}/publish", {"expected_row_version": saved["row_version"]}, 422)
    assert e.t("GET", f"/{wip_id}").json()["versions"][0]["lifecycle"] == "DRAFT"


# ── AC-13: authorization and isolation ───────────────────────────────────────────────────────


def test_template_authorization_and_trust_isolation(sessions: Sessions) -> None:
    e = Env(sessions, "T18E")
    tid, pub = e.published("RICH")
    viewer, vh = e.actor("viewer", (VIEW,))
    assert e.t("GET", "", client=viewer, headers=vh).json()["total"] == 1
    e.t("GET", f"/{tid}/versions/{pub['id']}", client=viewer, headers=vh, status=200)
    e.t("POST", "", {"template_code": "X", "name": "x", "structure": {}}, 403, client=viewer, headers=vh)
    e.t("PATCH", f"/{tid}", {"expected_row_version": 1, "name": "x"}, 403, client=viewer, headers=vh)
    e.t("POST", f"/{tid}/versions", {"from_version_id": pub["id"]}, 403, client=viewer, headers=vh)
    e.t("POST", f"/{tid}/retire", {"expected_row_version": 1, "reason": "x"}, 403, client=viewer, headers=vh)
    e.s(e.s1, "POST", "/adopt", e.adopt_body(pub["id"]), 403, client=viewer, headers=vh)
    manager, mh = e.actor("manager", (MANAGE,))
    e.t("POST", "", {"template_code": "BYMGR", "name": "x", "structure": {}}, 201, client=manager, headers=mh)
    e.t("GET", "", status=403, client=manager, headers=mh)

    # A School administrator can adopt for the School but never manages Trust templates (BR-08).
    sadmin, sh = e.actor("schooladmin", ("school.view", "academic.view", "academic.manage"), e.s1)
    e.t("GET", "", status=403, client=sadmin, headers=sh)
    e.t("POST", "", {"template_code": "SCH", "name": "x", "structure": {}}, 403, client=sadmin, headers=sh)
    e.t("PATCH", f"/{tid}", {"expected_row_version": 1, "name": "x"}, 403, client=sadmin, headers=sh)
    e.t("POST", f"/{tid}/versions/{pub['id']}/publish", {"expected_row_version": 1}, 403, client=sadmin, headers=sh)
    e.t("POST", f"/{tid}/retire", {"expected_row_version": 1, "reason": "x"}, 403, client=sadmin, headers=sh)
    e.t("GET", "/adoptions", status=403, client=sadmin, headers=sh)
    listed = e.s(e.s1, "GET", "", client=sadmin, headers=sh, status=200).json()
    assert [i["template_id"] for i in listed["items"]] == [tid]
    assert e.s(e.s1, "POST", "/preview", e.adopt_body(pub["id"]), 200, client=sadmin, headers=sh).json()["can_adopt"]
    e.s(e.s1, "POST", "/adopt", e.adopt_body(pub["id"]), 201, client=sadmin, headers=sh)
    e.s(e.s2, "POST", "/adopt", e.adopt_body(pub["id"], "SIB"), 403, client=sadmin, headers=sh)  # another School of the Trust
    # Viewing an academic structure is not authority to adopt.
    reader, rh = e.actor("reader", ("school.view", "academic.view"), e.s1)
    e.s(e.s1, "POST", "/adopt", e.adopt_body(pub["id"], "READER"), 403, client=reader, headers=rh)
    e.s(e.s1, "POST", "/preview", e.adopt_body(pub["id"], "READER"), 403, client=reader, headers=rh)
    e.s(e.s1, "GET", "", status=200, client=reader, headers=rh)

    # Another Trust reaches nothing: not the template, its versions, nor adoption by the old route.
    rival = Env(sessions, "T18E2")
    rival.t("GET", f"/{tid}", status=404)
    rival.t("GET", f"/{tid}/versions/{pub['id']}", status=404)
    rival.t("PATCH", f"/{tid}", {"expected_row_version": 1, "name": "Hijack"}, 404)
    rival.t("POST", f"/{tid}/retire", {"expected_row_version": 1, "reason": "x"}, 404)
    rival.s(rival.s1, "POST", "/preview", rival.adopt_body(pub["id"]), 404)
    rival.s(rival.s1, "POST", "/adopt", rival.adopt_body(pub["id"]), 404)
    old = rival.admin.post(f"{rival.base}/schools/{rival.s1}/academic-configs/from-template", headers=rival.hs1, json={
        "template_version_id": pub["id"], "config_code": "OLD", "name": "n", "effective_from": iso(TODAY)})
    assert old.status_code == 404
    assert rival.admin.get(f"{rival.base}/schools/{rival.s1}/academic-templates/{tid}/versions", headers=rival.hs1).status_code == 404
    assert rival.t("GET", "").json()["total"] == 0 and rival.s(rival.s1, "GET", "").json()["items"] == []
    assert rival.t("GET", "/adoptions").json()["total"] == 0
    rival.create("RICH")  # the same code in another Trust is allowed
    assert e.t("GET", "").json()["total"] == 2  # BYMGR + RICH (the rival's did not appear)
    # The legacy route still works for its own Trust and for product templates.
    ok = e.admin.post(f"{e.base}/schools/{e.s2}/academic-configs/from-template", headers=e.hs2, json={
        "template_version_id": pub["id"], "config_code": "LEGACY", "name": "n", "effective_from": iso(TODAY)})
    assert ok.status_code == 201, ok.text
    prod = e.t("GET", "/product-templates").json()["items"][0]["version_id"]
    assert e.admin.post(f"{e.base}/schools/{e.s2}/academic-configs/from-template", headers=e.hs2, json={
        "template_version_id": prod, "config_code": "PRODUCT", "name": "n", "effective_from": iso(TODAY)}).status_code == 201
    assert e.s(e.s2, "POST", "/preview", e.adopt_body(prod, "PRODUCT2"), 200).json()["origin"] == "PRODUCT"


# ── AC-14: concurrency ───────────────────────────────────────────────────────────────────────


def test_concurrent_publication_new_drafts_and_adoptions(sessions: Sessions) -> None:
    e = Env(sessions, "T18F")
    made = e.create("RACE")
    tid, ver = made["template"]["id"], made["versions"][0]
    barrier = threading.Barrier(2)

    def publish():
        barrier.wait(5)
        return e.t("POST", f"/{tid}/versions/{ver['id']}/publish", {"expected_row_version": ver["row_version"]})

    with ThreadPoolExecutor(2) as pool:
        results = [f.result() for f in (pool.submit(publish), pool.submit(publish))]
    assert sorted(r.status_code for r in results) == [200, 409], [r.text[:200] for r in results]
    published = e.t("GET", f"/{tid}").json()["versions"]
    assert [v["lifecycle"] for v in published] == ["PUBLISHED"]

    barrier2 = threading.Barrier(2)

    def new_draft():
        barrier2.wait(5)
        return e.t("POST", f"/{tid}/versions", {"from_version_id": ver["id"]})

    with ThreadPoolExecutor(2) as pool:
        drafts = [f.result() for f in (pool.submit(new_draft), pool.submit(new_draft))]
    assert sorted(r.status_code for r in drafts) == [201, 409], [r.text[:200] for r in drafts]
    assert sorted(v["version_number"] for v in e.t("GET", f"/{tid}").json()["versions"]) == [1, 2]

    barrier3 = threading.Barrier(2)

    def adopt():
        barrier3.wait(5)
        return e.s(e.s1, "POST", "/adopt", e.adopt_body(ver["id"], "RACECFG", activate=True))

    with ThreadPoolExecutor(2) as pool:
        adoptions = [f.result() for f in (pool.submit(adopt), pool.submit(adopt))]
    assert sorted(r.status_code for r in adoptions) == [201, 409], [r.text[:200] for r in adoptions]
    counts = e.counts(e.s1)
    assert counts["school_academic_config"] == 1 and counts["academic_subject"] == 3 and counts["academic_class"] == 3
    assert counts["curriculum_offering"] == 3 and counts["subject_group"] == 1 and counts["teaching_medium"] == 2
    # Two adoptions that do not collide both succeed, with no duplicate School masters.
    barrier4 = threading.Barrier(2)

    def adopt_plain(code: str):
        barrier4.wait(5)
        return e.s(e.s2, "POST", "/adopt", e.adopt_body(ver["id"], code))

    with ThreadPoolExecutor(2) as pool:
        both = [f.result() for f in (pool.submit(adopt_plain, "P1"), pool.submit(adopt_plain, "P2"))]
    assert [r.status_code for r in both] == [201, 201]
    counts2 = e.counts(e.s2)
    assert counts2["academic_subject"] == 3 and counts2["teaching_medium"] == 2 and counts2["school_academic_config"] == 2
    # Two creations of one code: one wins.
    barrier5 = threading.Barrier(2)

    def create_same():
        barrier5.wait(5)
        return e.t("POST", "", {"template_code": "SAMECODE", "name": "x", "structure": {}})

    with ThreadPoolExecutor(2) as pool:
        created = [f.result() for f in (pool.submit(create_same), pool.submit(create_same))]
    assert sorted(r.status_code for r in created) == [201, 409]


# ── AC-16: database guards ───────────────────────────────────────────────────────────────────


def test_database_guards_and_product_catalogue(sessions: Sessions) -> None:
    e = Env(sessions, "T18G")
    made = e.create("GUARD")
    tid, ver = made["template"]["id"], made["versions"][0]
    migrator = sessions.kw["info"]["migrator"]
    # The product-seeded catalogue is intact and read-only.
    assert sup.sql(sessions, "SELECT COUNT(*) FROM academic_template WHERE organization_id IS NULL AND status='ACTIVE'")[0][0] >= 3
    assert sup.sql(sessions, "SELECT COUNT(*) FROM academic_template_version v JOIN academic_template t ON t.id=v.template_id "
                             "WHERE t.organization_id IS NULL AND v.status='ACTIVE' AND v.origin_kind='PRODUCT_SEED'")[0][0] >= 3
    for statement in (
        "UPDATE academic_template SET name = 'x' WHERE organization_id IS NULL",
        "UPDATE academic_template SET status = 'INACTIVE' WHERE organization_id IS NULL",
        "UPDATE academic_template_version v JOIN academic_template t ON t.id = v.template_id SET v.structure_json = '{}' WHERE t.organization_id IS NULL",
        "UPDATE academic_template SET template_code = 'RENAMED' WHERE id = :t",
        "UPDATE academic_template SET organization_id = NULL WHERE id = :t",
        "UPDATE academic_template_version SET disclaimer = 'x' WHERE id = :v",  # not granted to the application
        "DELETE FROM academic_template_version WHERE id = :v",
        "DELETE FROM academic_template WHERE id = :t",
    ):
        with pytest.raises(DBAPIError):
            with sessions() as db, db.begin():
                db.execute(text(statement), {"t": tid, "v": ver["id"]})
    bad = (
        # a second draft of one template
        "INSERT INTO academic_template_version (template_id, version_number, version_label, structure_json, disclaimer, status, origin_kind, row_version) "
        "VALUES (:t, 9, 'v9', '{}', 'd', 'DRAFT', 'BLANK', 1)",
        "INSERT INTO academic_template_version (template_id, version_number, version_label, structure_json, disclaimer, status, origin_kind, row_version) "
        "VALUES (:t, 9, 'v9', '{}', 'd', 'PUBLISHED', 'BLANK', 1)",
        "INSERT INTO academic_template_version (template_id, version_number, version_label, structure_json, disclaimer, status, origin_kind, row_version) "
        "VALUES (:t, 9, 'v9', '{}', 'd', 'ACTIVE', 'ELSEWHERE', 1)",
        "INSERT INTO academic_template_version (template_id, version_number, version_label, structure_json, disclaimer, status, origin_kind, published_at, row_version) "
        "VALUES (:t, 9, 'v9', '{}', 'd', 'DRAFT', 'BLANK', UTC_TIMESTAMP(6), 1)",
        "INSERT INTO academic_template_version (template_id, version_number, version_label, structure_json, disclaimer, status, origin_kind, row_version) "
        "VALUES (:t, 1, 'dup', '{}', 'd', 'ACTIVE', 'BLANK', 1)",  # version number reused
        "INSERT INTO academic_template (organization_id, board_id, template_code, name, status, row_version) VALUES (NULL, NULL, 'PRODUCT_NO_BOARD', 'x', 'ACTIVE', 1)",
        "INSERT INTO academic_template (organization_id, template_code, name, status, row_version) VALUES (:o, 'GUARD', 'dup code', 'ACTIVE', 1)",
        "INSERT INTO academic_template (organization_id, template_code, name, status, row_version) VALUES (999999999, 'ORPHAN', 'x', 'ACTIVE', 1)",
    )
    for statement in bad:
        with pytest.raises(DBAPIError):
            with migrator() as m, m.begin():
                m.execute(text(statement), {"t": tid, "o": e.org})
    # Product and Trust codes live in separate namespaces.
    code = sup.sql(sessions, "SELECT template_code FROM academic_template WHERE organization_id IS NULL LIMIT 1")[0][0]
    ok = e.create(code)
    assert ok["template"]["template_code"] == code
    # Retirement is final at the database level too.
    retired = e.t("POST", f"/{tid}/retire", {"expected_row_version": 1, "reason": "done"}, 200).json()
    assert retired["status"] == "RETIRED"
    with pytest.raises(DBAPIError):
        with sessions() as db, db.begin():
            db.execute(text("UPDATE academic_template SET status = 'ACTIVE' WHERE id = :t"), {"t": tid})
    assert sup.sql(sessions, "SELECT status FROM academic_template_version WHERE template_id = :t", t=tid) == [("INACTIVE",)]
