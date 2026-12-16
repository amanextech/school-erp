"""SCH-024 / F-31: the curriculum must agree with the academic hierarchy.

level -> class -> section, stream -> section. Offerings, subject groups and medium
assignments point into that tree. One definition of "agrees" is used by every path
that can break it, so creation, replacement and activation cannot drift apart.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.academics.extended_models import (
    AcademicMediumAssignment,
    CurriculumOffering,
    SubjectGroup,
    SubjectGroupItem,
)
from app.academics.models import (
    AcademicClass,
    AcademicLevel,
    AcademicSection,
    AcademicStream,
    SchoolAcademicConfig,
)
from app.errors import Conflict
from app.organizations.models import ACTIVE


def lineage_problems(session: Session, cfg: SchoolAcademicConfig) -> set[str]:
    """Every contradiction between the active curriculum of ``cfg`` and its hierarchy."""

    def rows(model, *conditions):
        return session.scalars(
            select(model)
            .where(
                model.organization_id == cfg.organization_id,
                model.school_id == cfg.school_id,
                model.config_id == cfg.id,
                *conditions,
            )
            .execution_options(populate_existing=True)
        ).all()

    session.flush()  # pending changes are part of what is being judged
    levels = {r.id: r for r in rows(AcademicLevel)}
    classes = {r.id: r for r in rows(AcademicClass)}
    sections = {r.id: r for r in rows(AcademicSection)}
    streams = {r.id: r for r in rows(AcademicStream)}
    offerings = {r.id: r for r in rows(CurriculumOffering, CurriculumOffering.status == ACTIVE)}
    groups = {r.id: r for r in rows(SubjectGroup, SubjectGroup.status == ACTIVE)}
    found: set[str] = set()

    def targets(what: str, level_id=None, class_id=None, stream_id=None, section_id=None) -> None:
        """The units a record names, and the ancestors it names through them."""
        section = sections.get(section_id)
        cls = classes.get(class_id or (section.class_id if section else None))
        stream = streams.get(stream_id or (section.stream_id if section else None))
        level = levels.get(level_id or (cls.level_id if cls else None))
        for name, unit in (("level", level), ("class", cls), ("section", section), ("stream", stream)):
            if unit is not None and unit.status != ACTIVE:
                found.add(f"{what} uses an inactive {name}")
        if section is not None:
            if class_id is not None and section.class_id != class_id:
                found.add(f"{what} names a section outside its class")
            if stream_id is not None and section.stream_id != stream_id:
                found.add(f"{what} names a stream its section is not in")
        if level_id is not None and cls is not None and cls.level_id != level_id:
            found.add(f"{what} names a level its class is not in")
        if stream_id is not None and cls is not None and not cls.allows_streams:
            found.add(f"{what} names a stream for a class without streams")

    for o in offerings.values():
        targets(f"curriculum offering {o.id}", o.level_id, o.class_id, o.stream_id, o.section_id)
    for g in groups.values():
        targets(f"subject group {g.group_code}", class_id=g.class_id, stream_id=g.stream_id)
    for m in rows(AcademicMediumAssignment, AcademicMediumAssignment.status == ACTIVE):
        targets(
            f"medium assignment {m.id}",
            class_id=m.class_id, stream_id=m.stream_id, section_id=m.section_id,
        )

    for item in rows(SubjectGroupItem, SubjectGroupItem.status == ACTIVE):
        group, offering = groups.get(item.group_id), offerings.get(item.offering_id)
        if group is None or offering is None:
            continue
        section = sections.get(offering.section_id)
        offering_class = offering.class_id or (section.class_id if section else None)
        offering_stream = offering.stream_id or (section.stream_id if section else None)
        what = f"subject group {group.group_code}"
        if group.class_id is not None:
            if offering_class is not None and group.class_id != offering_class:
                found.add(f"{what} holds an offering of another class")
            cls = classes.get(group.class_id)
            if offering.level_id is not None and cls is not None and cls.level_id != offering.level_id:
                found.add(f"{what} holds an offering of another level")
        if group.stream_id is not None and offering_stream not in (None, group.stream_id):
            found.add(f"{what} holds an offering of another stream")
    return found


def require_no_new_problems(session: Session, cfg: SchoolAcademicConfig, before: set[str]) -> None:
    """Refuse a change that adds a contradiction. One that already existed does not block
    an unrelated correction; activation refuses it."""
    new = sorted(lineage_problems(session, cfg) - before)
    if new:
        raise Conflict(f"This change would leave the curriculum inconsistent: {new[0]}.")


def require_consistent(session: Session, cfg: SchoolAcademicConfig) -> None:
    problems = sorted(lineage_problems(session, cfg))
    if problems:
        raise Conflict(f"The curriculum is inconsistent and cannot be activated: {problems[0]}.")
