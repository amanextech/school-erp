"""TRUST-018: Trust-owned academic templates, adoption preview and adoption history.

Extends the SCH-010 academic template tables (ownership, a DRAFT state, provenance) and the existing template
application service. Three kinds of record stay distinct: product-seeded starter templates (read-only),
Trust-owned templates (this module) and School-owned operational configurations (copied on adoption, never
linked back). A template carries structure only: levels, departments, streams, classes, sections, teaching
mediums, subjects, curriculum offerings and subject groups, all by business code. Policies, settings,
working patterns, shifts, calendars and every transactional record stay with their own authorities.
"""

from __future__ import annotations

import json
from copy import deepcopy
from datetime import date, datetime
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.academics.extended_models import (
    GROUP_KINDS,
    OFFERING_TYPES,
    SUBJECT_CATEGORIES,
    AcademicMediumAssignment,
    AcademicSubject,
    CurriculumOffering,
    SubjectGroup,
    SubjectGroupItem,
    TeachingMedium,
)
from app.academics.models import (
    ACTIVE,
    DRAFT,
    INACTIVE,
    AcademicBoard,
    AcademicClass,
    AcademicDepartment,
    AcademicLevel,
    AcademicSection,
    AcademicStream,
    AcademicTemplate,
    AcademicTemplateVersion,
    SchoolAcademicConfig,
)
from app.audit.events import tenant_event
from app.authz.access import lock_organization, resolve
from app.authz.context import AuthContext, ScopeType
from app.db.columns import UTC_NOW
from app.errors import AccessDenied, Conflict, InvalidInput, NotFound
from app.validation import code_value, text_value

TRUST_DISCLAIMER = (
    "Trust-owned configurable template; a starting configuration only, not an officially certified "
    "or legally authoritative board specification."
)
MAX_STRUCTURE_BYTES = 512 * 1024
LIMITS = {
    "departments": 200, "streams": 200, "levels": 200, "classes": 500, "mediums": 50,
    "subjects": 500, "medium_assignments": 500, "offerings": 5000, "groups": 500,
}
STRUCTURE_KEYS = frozenset(LIMITS)
# Authoritative configuration that must never become a competing copy inside template JSON.
FORBIDDEN_KEYS = frozenset(
    {"settings", "policy", "policies", "working_patterns", "working_pattern", "shifts", "calendar",
     "calendars", "academic_years", "years", "terms", "fees", "progression", "progression_rules"}
)
ORIGIN_KINDS = ("BLANK", "PRODUCT_COPY", "SCHOOL_SNAPSHOT")
ASSIGNMENT_TARGETS = frozenset({"CONFIG", "CLASS", "STREAM"})
LIFECYCLE = {"DRAFT": "DRAFT", "ACTIVE": "PUBLISHED", "INACTIVE": "RETIRED"}


def _authorize(session: Session, ctx: AuthContext, permission: str) -> None:
    """Trust-level authority only; a School workspace never manages Trust templates (BR-08)."""
    if ctx.scope is ScopeType.SCHOOL:
        raise AccessDenied("A School workspace cannot manage Trust templates.")
    resolve(session, ctx).require(permission, None)


# ── Structure validation ─────────────────────────────────────────────────────────────────────


class _Checker:
    def __init__(self) -> None:
        self.errors: list[str] = []

    def code(self, value: Any, field: str, limit: int = 40) -> str | None:
        try:
            return code_value(value, field, limit)
        except InvalidInput as exc:
            self.errors.append(str(exc))
            return None

    def name(self, value: Any, field: str = "name", limit: int = 160) -> str | None:
        try:
            return text_value(value, field, limit)
        except InvalidInput as exc:
            self.errors.append(str(exc))
            return None

    def optional_text(self, value: Any, field: str, limit: int) -> str | None:
        if value is None:
            return None
        return self.name(value, field, limit)

    def order(self, row: dict, default: int, where: str) -> int:
        value = row.get("display_order", default)
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 100000:
            self.errors.append(f"{where}: display_order must be a whole number between 0 and 100000.")
            return default
        return value


def check_structure(raw: Any) -> tuple[dict[str, Any], list[str]]:
    """Normalize a template structure; returns ``(clean, errors)``. Every reference is by business code."""
    c = _Checker()
    if not isinstance(raw, dict):
        return {}, ["The template structure must be an object."]
    if len(json.dumps(raw, default=str)) > MAX_STRUCTURE_BYTES:
        return {}, ["The template structure is too large."]
    for key in raw:
        if key in FORBIDDEN_KEYS:
            c.errors.append(
                f"'{key}' is not part of a template: it is managed through its own typed settings authority."
            )
        elif key not in STRUCTURE_KEYS:
            c.errors.append(f"Unknown template section '{key}'.")
    clean: dict[str, Any] = {}
    for key, limit in LIMITS.items():
        rows = raw.get(key, [])
        if not isinstance(rows, list) or any(not isinstance(r, dict) for r in rows):
            c.errors.append(f"'{key}' must be a list of objects.")
            rows = []
        if len(rows) > limit:
            c.errors.append(f"'{key}' holds more than {limit} entries.")
            rows = rows[:limit]
        clean[key] = rows

    def unique(codes: list[str | None], label: str) -> set[str]:
        seen: set[str] = set()
        for code in codes:
            if code is None:
                continue
            if code.casefold() in {s.casefold() for s in seen}:
                c.errors.append(f"Duplicate {label} '{code}'.")
            seen.add(code)
        return seen

    departments = []
    for i, d in enumerate(clean["departments"], 1):
        departments.append({
            "department_code": c.code(d.get("department_code"), "department_code"),
            "name": c.name(d.get("name")),
            "display_order": c.order(d, i, "department"),
        })
    dept_codes = unique([d["department_code"] for d in departments], "department_code")

    def dept_ref(row: dict, where: str) -> str | None:
        ref = row.get("department_code")
        if ref in (None, ""):
            return None
        code = c.code(ref, "department_code")
        if code is not None and code not in dept_codes:
            c.errors.append(f"{where}: unknown department_code '{code}'.")
        return code

    streams = []
    for i, s in enumerate(clean["streams"], 1):
        streams.append({
            "stream_code": c.code(s.get("stream_code"), "stream_code"),
            "name": c.name(s.get("name")),
            "department_code": dept_ref(s, "stream"),
            "display_order": c.order(s, i, "stream"),
        })
    stream_codes = unique([s["stream_code"] for s in streams], "stream_code")

    levels = []
    seen_levels: set[str] = set()
    for i, lv in enumerate(clean["levels"], 1):
        code = c.code(lv.get("level_code"), "level_code")
        parent = lv.get("parent_level_code")
        parent_code = c.code(parent, "parent_level_code") if parent not in (None, "") else None
        if parent_code is not None and parent_code not in seen_levels:
            c.errors.append(f"level '{code}': parent_level_code '{parent_code}' must be listed before it.")
        if code:
            seen_levels.add(code)
        levels.append({
            "level_code": code, "name": c.name(lv.get("name")),
            "parent_level_code": parent_code, "display_order": c.order(lv, i, "level"),
        })
    level_codes = unique([lv["level_code"] for lv in levels], "level_code")

    classes = []
    class_info: dict[str, dict] = {}
    for i, cl in enumerate(clean["classes"], 1):
        code = c.code(cl.get("class_code"), "class_code")
        level_ref = cl.get("level_code")
        level_code = c.code(level_ref, "level_code") if level_ref not in (None, "") else None
        if level_code is not None and level_code not in level_codes:
            c.errors.append(f"class '{code}': unknown level_code '{level_code}'.")
        allows = cl.get("allows_streams", False)
        if not isinstance(allows, bool):
            c.errors.append(f"class '{code}': allows_streams must be true or false.")
            allows = False
        sections = cl.get("sections", [])
        if not isinstance(sections, list) or any(not isinstance(x, dict) for x in sections) or len(sections) > 100:
            c.errors.append(f"class '{code}': sections must be a list of at most 100 objects.")
            sections = []
        clean_sections = []
        for j, sec in enumerate(sections, 1):
            stream_ref = sec.get("stream_code")
            stream_code = c.code(stream_ref, "stream_code") if stream_ref not in (None, "") else None
            if stream_code is not None and stream_code not in stream_codes:
                c.errors.append(f"class '{code}': unknown stream_code '{stream_code}'.")
            capacity = sec.get("capacity")
            if capacity is not None and (isinstance(capacity, bool) or not isinstance(capacity, int) or not 1 <= capacity <= 100000):
                c.errors.append(f"class '{code}': capacity must be a whole number of at least 1.")
                capacity = None
            clean_sections.append({
                "section_code": c.code(sec.get("section_code"), "section_code"),
                "name": c.name(sec.get("name")), "stream_code": stream_code,
                "capacity": capacity, "display_order": c.order(sec, j, "section"),
            })
        unique([s["section_code"] for s in clean_sections], f"section_code of class {code}")
        row = {
            "class_code": code, "name": c.name(cl.get("name")), "level_code": level_code,
            "department_code": dept_ref(cl, f"class '{code}'"), "allows_streams": allows,
            "display_order": c.order(cl, i, "class"), "sections": clean_sections,
        }
        classes.append(row)
        if code:
            class_info[code] = row
    unique([cl["class_code"] for cl in classes], "class_code")

    mediums = []
    for m in clean["mediums"]:
        mediums.append({
            "medium_code": c.code(m.get("medium_code"), "medium_code"), "name": c.name(m.get("name")),
            "description": c.optional_text(m.get("description"), "description", 500),
        })
    medium_codes = unique([m["medium_code"] for m in mediums], "medium_code")

    subjects = []
    for sub in clean["subjects"]:
        category = str(sub.get("category", "CORE")).strip().upper()
        if category not in SUBJECT_CATEGORIES:
            c.errors.append(f"subject '{sub.get('subject_code')}': invalid category.")
        subjects.append({
            "subject_code": c.code(sub.get("subject_code"), "subject_code"), "name": c.name(sub.get("name")),
            "category": category, "description": c.optional_text(sub.get("description"), "description", 500),
            "department_code": dept_ref(sub, f"subject '{sub.get('subject_code')}'"),
        })
    subject_codes = unique([s["subject_code"] for s in subjects], "subject_code")

    def unit_refs(row: dict, where: str, *, level: bool) -> dict[str, str | None]:
        out: dict[str, str | None] = {}
        for field, valid in (("level_code", level_codes), ("class_code", set(class_info)), ("stream_code", stream_codes)):
            ref = row.get(field)
            if ref in (None, ""):
                out[field] = None
                continue
            if field == "level_code" and not level:
                c.errors.append(f"{where}: level_code is not used here.")
                out[field] = None
                continue
            code = c.code(ref, field)
            if code is not None and code not in valid:
                c.errors.append(f"{where}: unknown {field} '{code}'.")
            out[field] = code
        cls = class_info.get(out.get("class_code") or "")
        if cls is not None:
            if out.get("level_code") and cls["level_code"] != out["level_code"]:
                c.errors.append(f"{where}: class '{cls['class_code']}' does not belong to level '{out['level_code']}'.")
            if out.get("stream_code") and not cls["allows_streams"]:
                c.errors.append(f"{where}: class '{cls['class_code']}' does not allow streams.")
        return out

    assignments = []
    for a in clean["medium_assignments"]:
        kind = str(a.get("target_kind", "CONFIG")).strip().upper()
        refs = unit_refs(a, "medium assignment", level=False)
        medium = c.code(a.get("medium_code"), "medium_code")
        if medium is not None and medium not in medium_codes:
            c.errors.append(f"medium assignment: unknown medium_code '{medium}'.")
        if kind not in ASSIGNMENT_TARGETS:
            c.errors.append("medium assignment: target_kind must be CONFIG, CLASS or STREAM.")
        elif (kind == "CLASS") != bool(refs.get("class_code")) and kind != "STREAM" or (
            kind == "STREAM" and not refs.get("stream_code")
        ) or (kind == "CONFIG" and (refs.get("class_code") or refs.get("stream_code"))):
            c.errors.append("medium assignment: the target does not match target_kind.")
        primary = a.get("is_primary", True)
        if not isinstance(primary, bool):
            c.errors.append("medium assignment: is_primary must be true or false.")
            primary = True
        assignments.append({
            "medium_code": medium, "target_kind": kind, "class_code": refs.get("class_code"),
            "stream_code": refs.get("stream_code"), "is_primary": primary,
        })
    seen_assign: set[tuple] = set()
    for a in assignments:
        key = (a["medium_code"], a["target_kind"], a["class_code"], a["stream_code"])
        if key in seen_assign:
            c.errors.append("medium assignment: duplicate assignment.")
        seen_assign.add(key)

    offerings = []
    offering_refs: set[str] = set()
    seen_offer: set[tuple] = set()
    for i, o in enumerate(clean["offerings"], 1):
        ref = c.code(o.get("ref", f"O{i}"), "ref")
        refs = unit_refs(o, f"offering '{ref}'", level=True)
        subject = c.code(o.get("subject_code"), "subject_code")
        if subject is not None and subject not in subject_codes:
            c.errors.append(f"offering '{ref}': unknown subject_code '{subject}'.")
        kind = str(o.get("offering_type", "MANDATORY")).strip().upper()
        if kind not in OFFERING_TYPES:
            c.errors.append(f"offering '{ref}': offering_type must be MANDATORY or ELECTIVE.")
        if ref in offering_refs:
            c.errors.append(f"Duplicate offering ref '{ref}'.")
        if ref:
            offering_refs.add(ref)
        key = (subject, refs.get("level_code"), refs.get("class_code"), refs.get("stream_code"))
        if key in seen_offer:
            c.errors.append(f"offering '{ref}': the subject is already offered for the same target.")
        seen_offer.add(key)
        offerings.append({
            "ref": ref, "subject_code": subject, "level_code": refs.get("level_code"),
            "class_code": refs.get("class_code"), "stream_code": refs.get("stream_code"),
            "offering_type": kind, "display_order": c.order(o, i, "offering"),
        })

    groups = []
    for i, g in enumerate(clean["groups"], 1):
        code = c.code(g.get("group_code"), "group_code")
        refs = unit_refs(g, f"group '{code}'", level=False)
        kind = str(g.get("group_kind", "ELECTIVE_GROUP")).strip().upper()
        if kind not in GROUP_KINDS:
            c.errors.append(f"group '{code}': invalid group_kind.")
        low, high = g.get("min_select", 1), g.get("max_select", 1)
        if any(isinstance(v, bool) or not isinstance(v, int) for v in (low, high)) or not (0 <= low <= high and high >= 1):
            c.errors.append(f"group '{code}': min_select and max_select must satisfy 0 <= min <= max and max >= 1.")
            low, high = 1, 1
        items = g.get("items", [])
        if not isinstance(items, list) or any(not isinstance(x, str) for x in items):
            c.errors.append(f"group '{code}': items must be a list of offering refs.")
            items = []
        clean_items = []
        for item in items:
            ref = c.code(item, "item")
            if ref is not None and ref not in offering_refs:
                c.errors.append(f"group '{code}': unknown offering ref '{ref}'.")
            if ref in clean_items:
                c.errors.append(f"group '{code}': offering '{ref}' is listed twice.")
            clean_items.append(ref)
        if isinstance(high, int) and clean_items and high > len(clean_items):
            c.errors.append(f"group '{code}': max_select exceeds the number of items.")
        groups.append({
            "group_code": code, "name": c.name(g.get("name")), "group_kind": kind,
            "class_code": refs.get("class_code"), "stream_code": refs.get("stream_code"),
            "min_select": low, "max_select": high, "display_order": c.order(g, i, "group"), "items": clean_items,
        })
    unique([g["group_code"] for g in groups], "group_code")

    clean = {
        "departments": departments, "streams": streams, "levels": levels, "classes": classes,
        "mediums": mediums, "subjects": subjects, "medium_assignments": assignments,
        "offerings": offerings, "groups": groups,
    }
    return clean, c.errors


def require_valid_structure(raw: Any) -> dict[str, Any]:
    clean, errors = check_structure(raw)
    if errors:
        raise InvalidInput("Invalid template structure: " + " ".join(errors[:5]))
    return clean


# ── Adoption: curriculum steps, conflicts, preview ───────────────────────────────────────────


def _school_masters(session: Session, org: int, school: int):
    depts = {
        d.department_code.casefold(): d
        for d in session.scalars(
            select(AcademicDepartment).where(AcademicDepartment.organization_id == org, AcademicDepartment.school_id == school)
        ).all()
    }
    mediums = {
        m.medium_code.casefold(): m
        for m in session.scalars(
            select(TeachingMedium).where(TeachingMedium.organization_id == org, TeachingMedium.school_id == school)
        ).all()
    }
    subjects = {
        s.subject_code.casefold(): s
        for s in session.scalars(
            select(AcademicSubject).where(AcademicSubject.organization_id == org, AcademicSubject.school_id == school)
        ).all()
    }
    return depts, mediums, subjects


def _same(a: str | None, b: str | None) -> bool:
    return (a or "").strip().casefold() == (b or "").strip().casefold()


def plan_adoption(
    session: Session, org: int, school: int, clean: dict[str, Any], *, config_code: str,
    effective_from: date, effective_to: date | None, activate: bool,
) -> dict[str, Any]:
    """What adopting ``clean`` would create and reuse, and what blocks it. Reads only."""
    depts, mediums, subjects = _school_masters(session, org, school)
    conflicts: list[dict[str, str]] = []
    reuse = {"departments": 0, "teaching_mediums": 0, "subjects": 0}
    create = {
        "departments": 0, "teaching_mediums": 0, "subjects": 0, "streams": len(clean["streams"]),
        "levels": len(clean["levels"]), "classes": len(clean["classes"]),
        "sections": sum(len(c["sections"]) for c in clean["classes"]),
        "medium_assignments": len(clean["medium_assignments"]),
        "curriculum_offerings": len(clean["offerings"]), "subject_groups": len(clean["groups"]),
    }
    for d in clean["departments"]:
        existing = depts.get(d["department_code"].casefold())
        if existing is None:
            create["departments"] += 1
        elif existing.status == ACTIVE:
            reuse["departments"] += 1
        else:
            conflicts.append({"kind": "DEPARTMENT", "code": d["department_code"], "reason": "EXISTS_INACTIVE"})
    for key, masters, label, field, count in (
        ("mediums", mediums, "TEACHING_MEDIUM", "medium_code", "teaching_mediums"),
        ("subjects", subjects, "SUBJECT", "subject_code", "subjects"),
    ):
        for row in clean[key]:
            existing = masters.get(row[field].casefold())
            if existing is None:
                create[count] += 1
            elif existing.status != ACTIVE:
                conflicts.append({"kind": label, "code": row[field], "reason": "EXISTS_NOT_ACTIVE"})
            elif not _same(existing.name, row["name"]) or (
                label == "SUBJECT" and existing.category != row["category"]
            ):
                conflicts.append({"kind": label, "code": row[field], "reason": "EXISTS_DIFFERENT"})
            else:
                reuse[count] += 1
    version_in_use = session.scalar(
        select(func.max(SchoolAcademicConfig.version_number)).where(
            SchoolAcademicConfig.organization_id == org, SchoolAcademicConfig.school_id == school,
            SchoolAcademicConfig.config_code == config_code,
        )
    ) or 0
    if activate:
        for other in session.scalars(
            select(SchoolAcademicConfig).where(
                SchoolAcademicConfig.organization_id == org, SchoolAcademicConfig.school_id == school,
                SchoolAcademicConfig.config_code == config_code, SchoolAcademicConfig.status == ACTIVE,
            )
        ).all():
            if (effective_to is None or other.effective_from < effective_to) and (
                other.effective_to is None or effective_from < other.effective_to
            ):
                conflicts.append({
                    "kind": "CONFIGURATION", "code": config_code,
                    "reason": "ACTIVE_OVERLAP_LOCKED" if other.is_locked_for_history else "ACTIVE_OVERLAP",
                })
    return {
        "can_adopt": not conflicts, "next_config_version": version_in_use + 1,
        "will_create": create, "will_reuse": reuse, "conflicts": conflicts,
    }


def apply_curriculum_payload(
    session: Session, organization_id: int, school_id: int, cfg: SchoolAcademicConfig, payload: dict[str, Any], *,
    dept_map: dict[str, tuple[int, str]], stream_map: dict[str, int], level_map: dict[str, int],
    class_codes: dict[str, int], strict: bool,
) -> dict[str, Any]:
    """Teaching mediums, subjects, offerings and groups of a template (SCH-023/024), copied into the School.

    School-level masters are reused when an ACTIVE record with the same code and name already exists and are
    never changed; any other clash refuses the whole adoption (the caller's transaction rolls back).
    """
    summary = {"created": {"teaching_mediums": 0, "subjects": 0, "medium_assignments": 0,
                           "curriculum_offerings": 0, "subject_groups": 0},
               "reused": {"teaching_mediums": 0, "subjects": 0}}
    if not any(payload.get(k) for k in ("mediums", "subjects", "medium_assignments", "offerings", "groups")):
        return summary
    clean = payload if strict else require_valid_structure(payload)
    org, school = organization_id, school_id
    _depts, mediums, subjects = _school_masters(session, org, school)

    medium_ids: dict[str, int] = {}
    for m in clean["mediums"]:
        existing = mediums.get(m["medium_code"].casefold())
        if existing is not None:
            if existing.status != ACTIVE or not _same(existing.name, m["name"]):
                raise Conflict(f"Teaching medium '{m['medium_code']}' already exists with different details.")
            medium_ids[m["medium_code"]] = existing.id
            summary["reused"]["teaching_mediums"] += 1
            continue
        row = TeachingMedium(organization_id=org, school_id=school, medium_code=m["medium_code"], name=m["name"],
                             description=m["description"], is_default=False, status=ACTIVE, row_version=1)
        session.add(row)
        session.flush()
        medium_ids[m["medium_code"]] = row.id
        summary["created"]["teaching_mediums"] += 1

    subject_rows: dict[str, AcademicSubject] = {}
    for sub in clean["subjects"]:
        existing = subjects.get(sub["subject_code"].casefold())
        if existing is not None:
            if existing.status != ACTIVE or not _same(existing.name, sub["name"]) or existing.category != sub["category"]:
                raise Conflict(f"Subject '{sub['subject_code']}' already exists with different details.")
            subject_rows[sub["subject_code"]] = existing
            summary["reused"]["subjects"] += 1
            continue
        dept = dept_map.get(sub["department_code"]) if sub["department_code"] else None
        row = AcademicSubject(organization_id=org, school_id=school, subject_code=sub["subject_code"], name=sub["name"],
                              category=sub["category"], description=sub["description"],
                              department_id=dept[0] if dept else None, status=ACTIVE, row_version=1)
        session.add(row)
        session.flush()
        subject_rows[sub["subject_code"]] = row
        summary["created"]["subjects"] += 1

    medium_names = {m["medium_code"]: m["name"] for m in clean["mediums"]}
    for a in clean["medium_assignments"]:
        medium = session.get(TeachingMedium, medium_ids[a["medium_code"]])
        session.add(AcademicMediumAssignment(
            organization_id=org, school_id=school, config_id=cfg.id, medium_id=medium.id,
            medium_code_snapshot=medium.medium_code, medium_name_snapshot=medium.name or medium_names[a["medium_code"]],
            target_kind=a["target_kind"], class_id=class_codes.get(a["class_code"]) if a["class_code"] else None,
            stream_id=stream_map.get(a["stream_code"]) if a["stream_code"] else None,
            section_id=None, is_primary=a["is_primary"], status=ACTIVE, row_version=1,
        ))
        summary["created"]["medium_assignments"] += 1
    session.flush()

    offering_ids: dict[str, int] = {}
    for o in clean["offerings"]:
        subject = subject_rows[o["subject_code"]]
        row = CurriculumOffering(
            organization_id=org, school_id=school, config_id=cfg.id, subject_id=subject.id,
            subject_code_snapshot=subject.subject_code, subject_name_snapshot=subject.name,
            level_id=level_map.get(o["level_code"]) if o["level_code"] else None,
            class_id=class_codes.get(o["class_code"]) if o["class_code"] else None,
            stream_id=stream_map.get(o["stream_code"]) if o["stream_code"] else None,
            offering_type=o["offering_type"], display_order=o["display_order"], status=ACTIVE, row_version=1,
        )
        session.add(row)
        session.flush()
        offering_ids[o["ref"]] = row.id
        summary["created"]["curriculum_offerings"] += 1

    for g in clean["groups"]:
        group = SubjectGroup(
            organization_id=org, school_id=school, config_id=cfg.id, group_code=g["group_code"], name=g["name"],
            group_kind=g["group_kind"], class_id=class_codes.get(g["class_code"]) if g["class_code"] else None,
            stream_id=stream_map.get(g["stream_code"]) if g["stream_code"] else None,
            min_select=g["min_select"], max_select=g["max_select"], display_order=g["display_order"],
            status=ACTIVE, row_version=1,
        )
        session.add(group)
        session.flush()
        for n, ref in enumerate(g["items"], 1):
            session.add(SubjectGroupItem(
                organization_id=org, school_id=school, config_id=cfg.id, group_id=group.id,
                offering_id=offering_ids[ref], display_order=n, status=ACTIVE, row_version=1,
            ))
        summary["created"]["subject_groups"] += 1
    session.flush()

    from app.academics.curriculum_lineage import lineage_problems

    problems = lineage_problems(session, cfg)
    if problems:
        raise InvalidInput("The template curriculum does not agree with its hierarchy: " + ", ".join(sorted(problems)[:5]))
    return summary


def _version_for_adoption(session: Session, organization_id: int, template_version_id: int):
    tv = session.get(AcademicTemplateVersion, template_version_id)
    tmpl = session.get(AcademicTemplate, tv.template_id) if tv is not None else None
    if tv is None or tmpl is None or not (tmpl.organization_id is None or tmpl.organization_id == organization_id):
        raise NotFound("Academic template version not found.")
    if tv.status != ACTIVE or tmpl.status != ACTIVE:
        raise Conflict("Only a published version of an active template can be adopted.")
    return tmpl, tv


def preview_adoption(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, *, template_version_id: int,
    config_code: str, effective_from: date, effective_to: date | None, activate: bool,
) -> dict[str, Any]:
    from app.academics.service import _require_school, _validate_half_open
    from app.db.transaction import service_transaction

    if session.in_transaction():
        session.rollback()
    code = code_value(config_code, "config_code", 40)
    _validate_half_open(effective_from, effective_to, required_from=True)
    with service_transaction(session):
        _, _, _acc = _require_school(session, ctx, school_id, "academic.manage")
        _acc.require_unconfined("academic.manage", ("DEPARTMENT",), school_id)  # R2 fail-closed bulk path
        tmpl, tv = _version_for_adoption(session, organization_id, template_version_id)
        clean, errors = check_structure(tv.structure_json)
        result: dict[str, Any] = {
            "template_id": tmpl.id, "template_code": tmpl.template_code, "template_name": tmpl.name,
            "template_version_id": tv.id, "template_version_number": tv.version_number,
            "origin": "TRUST" if tmpl.organization_id is not None else "PRODUCT",
            "validation_errors": errors,
        }
        if errors:
            return result | {"can_adopt": False, "next_config_version": None, "will_create": {}, "will_reuse": {}, "conflicts": []}
        return result | plan_adoption(
            session, organization_id, school_id, clean, config_code=code,
            effective_from=effective_from, effective_to=effective_to, activate=activate,
        )


def adopt_template(
    session: Session, ctx: AuthContext, user_id: int, organization_id: int, school_id: int, *,
    template_version_id: int, config_code: str, name: str, effective_from: date,
    effective_to: date | None, activate: bool,
) -> tuple[SchoolAcademicConfig, dict[str, Any]]:
    """Explicit, atomic adoption of one published version into one School (BR-04, BR-10)."""
    from app.academics.service import _require_school, _validate_half_open, apply_template_in_transaction
    from app.db.transaction import service_transaction

    if session.in_transaction():
        session.rollback()
    code = code_value(config_code, "config_code", 40)
    clean_name = text_value(name, "name", 160)
    _validate_half_open(effective_from, effective_to, required_from=True)
    with service_transaction(session):
        _, _, _acc = _require_school(session, ctx, school_id, "academic.manage", lock_school=True)
        _acc.require_unconfined("academic.manage", ("DEPARTMENT",), school_id)  # R2 fail-closed bulk path
        _version_for_adoption(session, organization_id, template_version_id)
        cfg, summary = apply_template_in_transaction(
            session, ctx, user_id, organization_id, school_id, template_version_id=template_version_id,
            code=code, clean_name=clean_name, effective_from=effective_from, effective_to=effective_to,
            activate=activate, strict=True,
        )
        tenant_event(session, ctx, "academic.config.adopt_template", cfg, changes={
            "template_version_id": template_version_id, "config_code": cfg.config_code,
            "version_number": cfg.version_number, "result": summary,
        })
        return cfg, summary


# ── Trust template management ────────────────────────────────────────────────────────────────


def _template(session: Session, org: int, template_id: int, *, lock: bool = False) -> AcademicTemplate:
    stmt = select(AcademicTemplate).where(AcademicTemplate.organization_id == org, AcademicTemplate.id == template_id)
    row = session.scalar(stmt.with_for_update() if lock else stmt)
    if row is None:
        raise NotFound("Template not found.")
    return row


def _version(session: Session, template_id: int, version_id: int, *, lock: bool = False) -> AcademicTemplateVersion:
    stmt = select(AcademicTemplateVersion).where(
        AcademicTemplateVersion.template_id == template_id, AcademicTemplateVersion.id == version_id
    )
    row = session.scalar(stmt.with_for_update() if lock else stmt)
    if row is None:
        raise NotFound("Template version not found.")
    return row


def _board(session: Session, board_id: int | None) -> int | None:
    if board_id is None:
        return None
    board = session.get(AcademicBoard, board_id)
    if board is None or board.status != ACTIVE:
        raise InvalidInput("The academic board was not found.")
    return board.id


def _new_version(
    session: Session, ctx: AuthContext, tmpl: AcademicTemplate, number: int, structure: dict[str, Any],
    *, origin: str, origin_version_id: int | None, label: str | None, note: str | None,
) -> AcademicTemplateVersion:
    row = AcademicTemplateVersion(
        template_id=tmpl.id, version_number=number, version_label=(label or f"v{number}")[:40],
        structure_json=structure, disclaimer=TRUST_DISCLAIMER, status=DRAFT, origin_kind=origin,
        origin_version_id=origin_version_id, change_note=note, created_by_user_id=ctx.actor_user_id, row_version=1,
    )
    session.add(row)
    try:
        with session.begin_nested():
            session.flush()
    except IntegrityError as exc:  # a concurrent draft or version number (database-enforced)
        raise Conflict("The template already has a draft version.") from exc
    return row


def snapshot_school_config(session: Session, org: int, school: int, cfg: SchoolAcademicConfig) -> tuple[dict, dict]:
    """A reusable, code-only snapshot of a School configuration: no ids, people, campuses or transactions."""
    def rows(model, *extra):
        return session.scalars(
            select(model).where(model.organization_id == org, model.school_id == school,
                                model.config_id == cfg.id, *extra).order_by(model.display_order, model.id)
        ).all()

    excluded = {"section_level_offerings": 0, "section_medium_assignments": 0, "inactive_records": 0}
    dept_by_id = {
        d.id: d for d in session.scalars(
            select(AcademicDepartment).where(AcademicDepartment.organization_id == org,
                                             AcademicDepartment.school_id == school)).all()
    }
    used_depts: set[int] = set()

    def dept_code(department_id: int | None) -> str | None:
        d = dept_by_id.get(department_id) if department_id else None
        if d is None or d.status != ACTIVE:
            return None
        used_depts.add(d.id)
        return d.department_code

    streams = [s for s in rows(AcademicStream)]
    levels = [lv for lv in rows(AcademicLevel)]
    classes = [cl for cl in rows(AcademicClass)]
    sections = [s for s in rows(AcademicSection)]
    excluded["inactive_records"] += sum(1 for r in (*streams, *levels, *classes, *sections) if r.status != ACTIVE)
    streams = [s for s in streams if s.status == ACTIVE]
    levels = [lv for lv in levels if lv.status == ACTIVE]
    classes = [cl for cl in classes if cl.status == ACTIVE]
    sections = [s for s in sections if s.status == ACTIVE]
    level_code = {lv.id: lv.level_code for lv in levels}
    stream_code = {s.id: s.stream_code for s in streams}
    class_code = {cl.id: cl.class_code for cl in classes}

    snap: dict[str, Any] = {
        "streams": [{"stream_code": s.stream_code, "name": s.name, "department_code": dept_code(s.department_id),
                     "display_order": s.display_order} for s in streams],
        "levels": [], "classes": [],
    }
    done: set[int] = set()
    pending = list(levels)
    while pending:  # parents first, so the template can be applied in order
        progressed = False
        for lv in list(pending):
            if lv.parent_level_id is None or lv.parent_level_id in done or lv.parent_level_id not in level_code:
                snap["levels"].append({
                    "level_code": lv.level_code, "name": lv.name, "display_order": lv.display_order,
                    "parent_level_code": level_code.get(lv.parent_level_id) if lv.parent_level_id else None,
                })
                done.add(lv.id)
                pending.remove(lv)
                progressed = True
        if not progressed:
            raise Conflict("The level hierarchy contains a cycle and cannot be snapshotted.")
    for cl in classes:
        snap["classes"].append({
            "class_code": cl.class_code, "name": cl.name, "level_code": level_code.get(cl.level_id),
            "department_code": dept_code(cl.department_id), "allows_streams": cl.allows_streams,
            "display_order": cl.display_order,
            "sections": [{"section_code": s.section_code, "name": s.name, "stream_code": stream_code.get(s.stream_id),
                          "capacity": s.capacity, "display_order": s.display_order}
                         for s in sections if s.class_id == cl.id],
        })

    medium_rows = {m.id: m for m in session.scalars(select(TeachingMedium).where(
        TeachingMedium.organization_id == org, TeachingMedium.school_id == school, TeachingMedium.status == ACTIVE)).all()}
    used_mediums: set[int] = set()
    snap["medium_assignments"] = []
    for a in session.scalars(select(AcademicMediumAssignment).where(
            AcademicMediumAssignment.organization_id == org, AcademicMediumAssignment.school_id == school,
            AcademicMediumAssignment.config_id == cfg.id, AcademicMediumAssignment.status == ACTIVE
    ).order_by(AcademicMediumAssignment.id)).all():
        if a.target_kind == "SECTION":
            excluded["section_medium_assignments"] += 1
        elif a.medium_id in medium_rows and (a.class_id is None or a.class_id in class_code) and (
                a.stream_id is None or a.stream_id in stream_code):
            used_mediums.add(a.medium_id)
            snap["medium_assignments"].append({
                "medium_code": medium_rows[a.medium_id].medium_code, "target_kind": a.target_kind,
                "class_code": class_code.get(a.class_id), "stream_code": stream_code.get(a.stream_id),
                "is_primary": a.is_primary,
            })
    snap["mediums"] = [{"medium_code": m.medium_code, "name": m.name, "description": m.description}
                       for m in medium_rows.values() if m.id in used_mediums]

    subject_rows = {s.id: s for s in session.scalars(select(AcademicSubject).where(
        AcademicSubject.organization_id == org, AcademicSubject.school_id == school,
        AcademicSubject.status == ACTIVE)).all()}
    offering_ref: dict[int, str] = {}
    snap["offerings"] = []
    used_subjects: set[int] = set()
    for o in rows(CurriculumOffering, CurriculumOffering.status == ACTIVE):
        if o.section_id is not None:
            excluded["section_level_offerings"] += 1
            continue
        if o.subject_id not in subject_rows or (o.level_id and o.level_id not in level_code) or (
                o.class_id and o.class_id not in class_code) or (o.stream_id and o.stream_id not in stream_code):
            continue
        ref = f"O{len(offering_ref) + 1}"
        offering_ref[o.id] = ref
        used_subjects.add(o.subject_id)
        snap["offerings"].append({
            "ref": ref, "subject_code": subject_rows[o.subject_id].subject_code,
            "level_code": level_code.get(o.level_id), "class_code": class_code.get(o.class_id),
            "stream_code": stream_code.get(o.stream_id), "offering_type": o.offering_type,
            "display_order": o.display_order,
        })
    snap["subjects"] = [
        {"subject_code": s.subject_code, "name": s.name, "category": s.category, "description": s.description,
         "department_code": dept_code(s.department_id)}
        for s in subject_rows.values() if s.id in used_subjects
    ]
    snap["groups"] = []
    for g in rows(SubjectGroup, SubjectGroup.status == ACTIVE):
        items = [offering_ref[i.offering_id] for i in session.scalars(select(SubjectGroupItem).where(
            SubjectGroupItem.organization_id == org, SubjectGroupItem.school_id == school,
            SubjectGroupItem.config_id == cfg.id, SubjectGroupItem.group_id == g.id,
            SubjectGroupItem.status == ACTIVE).order_by(SubjectGroupItem.display_order, SubjectGroupItem.id)).all()
            if i.offering_id in offering_ref]
        if g.class_id and g.class_id not in class_code or g.stream_id and g.stream_id not in stream_code:
            continue
        snap["groups"].append({
            "group_code": g.group_code, "name": g.name, "group_kind": g.group_kind,
            "class_code": class_code.get(g.class_id), "stream_code": stream_code.get(g.stream_id),
            "min_select": g.min_select, "max_select": min(g.max_select, max(len(items), 1)) if items else g.max_select,
            "display_order": g.display_order, "items": items,
        })
    snap["departments"] = [
        {"department_code": d.department_code, "name": d.name, "display_order": d.display_order}
        for d in dept_by_id.values() if d.id in used_depts
    ]
    return snap, excluded


def create_template(
    session: Session, ctx: AuthContext, organization_id: int, *, template_code: str, name: str,
    description: str | None = None, board_id: int | None = None, source_kind: str = "BLANK",
    product_version_id: int | None = None, school_id: int | None = None, config_id: int | None = None,
    structure: dict[str, Any] | None = None, version_label: str | None = None, change_note: str | None = None,
) -> tuple[AcademicTemplate, AcademicTemplateVersion, dict[str, Any]]:
    """A Trust-owned template with its first DRAFT version, blank, copied from a product template or
    snapshotted from a School configuration of this Trust (the source is only read)."""
    lock_organization(session, organization_id, exclusive=False)
    _authorize(session, ctx, "trust_template.manage")
    kind = (source_kind or "").strip().upper()
    if kind not in ORIGIN_KINDS:
        raise InvalidInput("source_kind must be BLANK, PRODUCT_COPY or SCHOOL_SNAPSHOT.")
    code = code_value(template_code, "template_code", 64)
    clean_name = text_value(name, "name", 160)
    desc = text_value(description, "description", 500) if description else None
    extra: dict[str, Any] = {}
    origin_version_id = None
    if kind == "PRODUCT_COPY":
        src = session.get(AcademicTemplateVersion, product_version_id) if product_version_id else None
        src_tmpl = session.get(AcademicTemplate, src.template_id) if src else None
        if src is None or src_tmpl is None or src_tmpl.organization_id is not None or src.status != ACTIVE:
            raise NotFound("Product template version not found.")
        payload = deepcopy(src.structure_json or {})
        origin_version_id = src.id
        board_id = board_id or src_tmpl.board_id
    elif kind == "SCHOOL_SNAPSHOT":
        if school_id is None or config_id is None:
            raise InvalidInput("school_id and config_id are required for a School snapshot.")
        access = resolve(session, ctx)
        access.require("academic.view", school_id)
        cfg = session.scalar(select(SchoolAcademicConfig).where(
            SchoolAcademicConfig.organization_id == organization_id, SchoolAcademicConfig.school_id == school_id,
            SchoolAcademicConfig.id == config_id))
        if cfg is None:
            raise NotFound("School academic configuration not found in this Trust.")
        payload, excluded = snapshot_school_config(session, organization_id, school_id, cfg)
        extra["excluded"] = excluded
        if board_id is None and cfg.source_board_id:
            board_id = cfg.source_board_id
    else:
        payload = deepcopy(structure) if structure is not None else {}
    clean, errors = check_structure(payload)
    if errors and kind != "BLANK":
        # A copied product or School structure is stored as it is; a draft may be incomplete, publishing re-checks.
        clean = payload
    elif errors:
        raise InvalidInput("Invalid template structure: " + " ".join(errors[:5]))
    tmpl = AcademicTemplate(
        organization_id=organization_id, board_id=_board(session, board_id), template_code=code, name=clean_name,
        description=desc, status=ACTIVE, created_by_user_id=ctx.actor_user_id, row_version=1,
    )
    session.add(tmpl)
    try:
        with session.begin_nested():
            session.flush()
    except IntegrityError as exc:
        raise Conflict("A template with that code already exists in this Trust.") from exc
    version = _new_version(session, ctx, tmpl, 1, clean, origin=kind if kind != "BLANK" else "BLANK",
                           origin_version_id=origin_version_id, label=version_label, note=change_note)
    tenant_event(session, ctx, "academic_template.created", tmpl, changes={
        "template_code": code, "source": kind, "version": 1, "school_snapshot": school_id is not None,
        "validation_errors": len(errors)})
    extra["validation_errors"] = errors
    return tmpl, version, extra


def update_template(
    session: Session, ctx: AuthContext, organization_id: int, template_id: int, *, expected_row_version: int,
    changes: dict[str, Any],
) -> AcademicTemplate:
    lock_organization(session, organization_id, exclusive=False)
    _authorize(session, ctx, "trust_template.manage")
    tmpl = _template(session, organization_id, template_id, lock=True)
    if tmpl.row_version != expected_row_version:
        raise Conflict("The template was modified concurrently.")
    if tmpl.status != ACTIVE:
        raise Conflict("A retired template is closed.")
    changed = []
    if "name" in changes:
        tmpl.name = text_value(changes["name"], "name", 160)
        changed.append("name")
    if "description" in changes:
        tmpl.description = text_value(changes["description"], "description", 500) if changes["description"] else None
        changed.append("description")
    if "board_id" in changes:
        tmpl.board_id = _board(session, changes["board_id"])
        changed.append("board_id")
    if not changed:
        raise InvalidInput("Nothing to change.")
    tmpl.row_version += 1
    session.flush()
    tenant_event(session, ctx, "academic_template.updated", tmpl, changes={"fields": changed})
    return tmpl


def update_draft(
    session: Session, ctx: AuthContext, organization_id: int, template_id: int, version_id: int, *,
    expected_row_version: int, structure: dict[str, Any] | None = None, version_label: str | None = None,
    change_note: str | None = None, fields: set[str],
) -> AcademicTemplateVersion:
    lock_organization(session, organization_id, exclusive=False)
    _authorize(session, ctx, "trust_template.manage")
    tmpl = _template(session, organization_id, template_id, lock=True)
    ver = _version(session, tmpl.id, version_id, lock=True)
    if ver.row_version != expected_row_version:
        raise Conflict("The version was modified concurrently.")
    if ver.status != DRAFT or tmpl.status != ACTIVE:
        raise Conflict("A published or retired version is immutable; create a new draft version.")
    if "structure" in fields:
        clean, errors = check_structure(structure)
        if errors and any(e.startswith(("The template structure", "Unknown", "'")) for e in errors):
            raise InvalidInput("Invalid template structure: " + " ".join(errors[:5]))
        ver.structure_json = structure if errors else clean  # a draft may be incomplete; publishing re-checks
    if "version_label" in fields:
        ver.version_label = text_value(version_label, "version_label", 40)
    if "change_note" in fields:
        ver.change_note = text_value(change_note, "change_note", 500) if change_note else None
    ver.row_version += 1
    session.flush()
    tenant_event(session, ctx, "academic_template_version.updated", tmpl, changes={
        "version_id": ver.id,
        "template_id": tmpl.id, "version_number": ver.version_number, "fields": sorted(fields)})
    return ver


def publish_version(
    session: Session, ctx: AuthContext, organization_id: int, template_id: int, version_id: int, *,
    expected_row_version: int,
) -> AcademicTemplateVersion:
    """Validate and publish a draft. From then on the version cannot change (service and database)."""
    lock_organization(session, organization_id, exclusive=False)
    _authorize(session, ctx, "trust_template.manage")
    tmpl = _template(session, organization_id, template_id, lock=True)
    ver = _version(session, tmpl.id, version_id, lock=True)
    if ver.row_version != expected_row_version:
        raise Conflict("The version was modified concurrently.")
    if tmpl.status != ACTIVE:
        raise Conflict("A retired template cannot publish versions.")
    if ver.status != DRAFT:
        raise Conflict("Only a draft version can be published.")
    clean = require_valid_structure(ver.structure_json)
    if not any(clean[k] for k in clean):
        raise InvalidInput("An empty template cannot be published.")
    now = session.scalar(select(UTC_NOW))  # before any change, so autoflush cannot split the update
    ver.structure_json = clean
    ver.status = ACTIVE
    ver.published_at = now
    ver.published_by_user_id = ctx.actor_user_id
    ver.row_version += 1
    session.flush()
    tenant_event(session, ctx, "academic_template_version.published", tmpl, changes={
        "version_id": ver.id,
        "template_id": tmpl.id, "template_code": tmpl.template_code, "version_number": ver.version_number})
    return ver


def new_draft_version(
    session: Session, ctx: AuthContext, organization_id: int, template_id: int, *, from_version_id: int,
    version_label: str | None = None, change_note: str | None = None,
) -> AcademicTemplateVersion:
    lock_organization(session, organization_id, exclusive=False)
    _authorize(session, ctx, "trust_template.manage")
    tmpl = _template(session, organization_id, template_id, lock=True)
    if tmpl.status != ACTIVE:
        raise Conflict("A retired template cannot receive a new version.")
    src = _version(session, tmpl.id, from_version_id)
    if src.status == DRAFT:
        raise Conflict("Publish the draft or edit it; a new version is created from a published one.")
    # Locking reads: a plain read would miss a draft committed after this transaction's snapshot.
    held = session.execute(select(AcademicTemplateVersion.status, AcademicTemplateVersion.version_number).where(
        AcademicTemplateVersion.template_id == tmpl.id).with_for_update()).all()
    if any(status == DRAFT for status, _ in held):
        raise Conflict("The template already has a draft version.")
    number = max((n for _, n in held), default=0) + 1
    ver = _new_version(session, ctx, tmpl, number, deepcopy(src.structure_json or {}), origin="VERSION_COPY",
                       origin_version_id=src.id, label=version_label,
                       note=text_value(change_note, "change_note", 500) if change_note else None)
    tenant_event(session, ctx, "academic_template_version.created", tmpl, changes={
        "version_id": ver.id,
        "template_id": tmpl.id, "version_number": number, "from_version": src.version_number})
    return ver


def retire_template(
    session: Session, ctx: AuthContext, organization_id: int, template_id: int, *, expected_row_version: int,
    reason: str,
) -> AcademicTemplate:
    """No new adoption; previous adoptions, their versions and history stay exactly as they were."""
    lock_organization(session, organization_id, exclusive=False)
    _authorize(session, ctx, "trust_template.manage")
    clean_reason = text_value(reason, "reason", 500)
    tmpl = _template(session, organization_id, template_id, lock=True)
    if tmpl.row_version != expected_row_version:
        raise Conflict("The template was modified concurrently.")
    if tmpl.status != ACTIVE:
        raise Conflict("The template is already retired.")
    for ver in session.scalars(select(AcademicTemplateVersion).where(
            AcademicTemplateVersion.template_id == tmpl.id, AcademicTemplateVersion.status != INACTIVE
    ).with_for_update()).all():
        ver.status = INACTIVE
        ver.row_version += 1
    tmpl.status = INACTIVE
    tmpl.retired_at = session.scalar(select(UTC_NOW))
    tmpl.row_version += 1
    session.flush()
    tenant_event(session, ctx, "academic_template.retired", tmpl, changes={"reason": clean_reason})
    return tmpl


# ── Reads ────────────────────────────────────────────────────────────────────────────────────


def list_templates(
    session: Session, ctx: AuthContext, organization_id: int, *, status: str = "ALL", q: str | None = None,
    board_id: int | None = None, limit: int = 20, offset: int = 0,
) -> tuple[list[dict[str, Any]], int]:
    _authorize(session, ctx, "trust_template.view")
    conditions = [AcademicTemplate.organization_id == organization_id]
    wanted = (status or "ALL").strip().upper()
    if wanted not in ("ALL", "ACTIVE", "RETIRED"):
        raise InvalidInput("status must be ALL, ACTIVE or RETIRED.")
    if wanted != "ALL":
        conditions.append(AcademicTemplate.status == (ACTIVE if wanted == "ACTIVE" else INACTIVE))
    if board_id is not None:
        conditions.append(AcademicTemplate.board_id == board_id)
    if q and q.strip():
        pattern = "%" + q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        conditions.append(or_(AcademicTemplate.template_code.like(pattern, escape="\\"),
                              AcademicTemplate.name.like(pattern, escape="\\")))
    total = session.scalar(select(func.count()).select_from(AcademicTemplate).where(*conditions)) or 0
    rows = session.scalars(select(AcademicTemplate).where(*conditions).order_by(AcademicTemplate.id.desc())
                           .limit(limit).offset(offset)).all()
    items = []
    for t in rows:
        versions = session.scalars(select(AcademicTemplateVersion).where(
            AcademicTemplateVersion.template_id == t.id).order_by(AcademicTemplateVersion.version_number.desc())).all()
        published = [v for v in versions if v.status == ACTIVE]
        items.append({
            "template": t, "latest_version_number": versions[0].version_number if versions else None,
            "latest_published_version_id": published[0].id if published else None,
            "latest_published_version_number": published[0].version_number if published else None,
            "has_draft": any(v.status == DRAFT for v in versions),
        })
    return items, total


def get_template(session: Session, ctx: AuthContext, organization_id: int, template_id: int) -> dict[str, Any]:
    _authorize(session, ctx, "trust_template.view")
    tmpl = _template(session, organization_id, template_id)
    versions = session.scalars(select(AcademicTemplateVersion).where(
        AcademicTemplateVersion.template_id == tmpl.id).order_by(AcademicTemplateVersion.version_number.desc())).all()
    return {"template": tmpl, "versions": list(versions)}


def get_version(session: Session, ctx: AuthContext, organization_id: int, template_id: int, version_id: int):
    _authorize(session, ctx, "trust_template.view")
    tmpl = _template(session, organization_id, template_id)
    ver = _version(session, tmpl.id, version_id)
    _clean, errors = check_structure(ver.structure_json)
    return tmpl, ver, errors


def list_product_templates(session: Session, ctx: AuthContext) -> list[dict[str, Any]]:
    """Product-seeded starter templates a Trust can copy from."""
    _authorize(session, ctx, "trust_template.view")
    out = []
    for t in session.scalars(select(AcademicTemplate).where(
            AcademicTemplate.organization_id.is_(None), AcademicTemplate.status == ACTIVE
    ).order_by(AcademicTemplate.id)).all():
        v = session.scalar(select(AcademicTemplateVersion).where(
            AcademicTemplateVersion.template_id == t.id, AcademicTemplateVersion.status == ACTIVE
        ).order_by(AcademicTemplateVersion.version_number.desc()))
        out.append({"template": t, "version": v})
    return out


def list_adoptions(
    session: Session, organization_id: int, *, school_id: int | None = None, template_id: int | None = None,
    template_version_id: int | None = None, limit: int = 20, offset: int = 0,
) -> tuple[list[dict[str, Any]], int]:
    """Adoption provenance: the School configuration records its source template version, adopter and date.
    No separate tracking table is needed. Failed adoptions create nothing, so every entry is an adoption."""
    C, V, T = SchoolAcademicConfig, AcademicTemplateVersion, AcademicTemplate
    conditions = [C.organization_id == organization_id, T.organization_id == organization_id]
    if school_id is not None:
        conditions.append(C.school_id == school_id)
    if template_id is not None:
        conditions.append(T.id == template_id)
    if template_version_id is not None:
        conditions.append(V.id == template_version_id)
    base = (
        select(C, V, T)
        .join(V, V.id == C.source_template_version_id)
        .join(T, T.id == V.template_id)
        .where(*conditions)
    )
    total = session.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = session.execute(base.order_by(C.id.desc()).limit(limit).offset(offset)).all()
    return [{"config": c, "version": v, "template": t, "outcome": "ADOPTED"} for c, v, t in rows], total


def list_school_adoptions(
    session: Session, organization_id: int, school_id: int, *, limit: int = 20, offset: int = 0
) -> tuple[list[dict[str, Any]], int]:
    """Every template adoption (Trust-owned or product) recorded on this School's configurations."""
    C, V, T = SchoolAcademicConfig, AcademicTemplateVersion, AcademicTemplate
    base = (select(C, V, T).join(V, V.id == C.source_template_version_id).join(T, T.id == V.template_id)
            .where(C.organization_id == organization_id, C.school_id == school_id))
    total = session.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = session.execute(base.order_by(C.id.desc()).limit(limit).offset(offset)).all()
    return [{"config": c, "version": v, "template": t, "outcome": "ADOPTED"} for c, v, t in rows], total


def list_published_for_school(
    session: Session, organization_id: int, *, limit: int = 20, offset: int = 0
) -> tuple[list[dict[str, Any]], int]:
    """Active Trust templates with a published version, for a School administrator choosing one to adopt."""
    T, V = AcademicTemplate, AcademicTemplateVersion
    conditions = [T.organization_id == organization_id, T.status == ACTIVE]
    published = select(V.template_id).where(V.status == ACTIVE)
    total = session.scalar(select(func.count()).select_from(T).where(*conditions, T.id.in_(published))) or 0
    items = []
    for t in session.scalars(select(T).where(*conditions, T.id.in_(published)).order_by(T.id.desc())
                             .limit(limit).offset(offset)).all():
        v = session.scalar(select(V).where(V.template_id == t.id, V.status == ACTIVE).order_by(V.version_number.desc()))
        items.append({"template": t, "version": v})
    return items, total
