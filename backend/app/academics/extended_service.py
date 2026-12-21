"""Services for SCH-023 (Mediums), SCH-024 (Subjects/Curriculum), and SCH-027 (Working Patterns/Shifts)."""

from __future__ import annotations

from datetime import date, datetime, timedelta
import re
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.academics.extended_models import (
    GROUP_KINDS,
    MEDIUM_TARGET_KINDS,
    OFFERING_TYPES,
    SUBJECT_CATEGORIES,
    VALID_WEEKDAYS,
    WORKING_PATTERN_TYPES,
    AcademicMediumAssignment,
    AcademicSubject,
    CurriculumOffering,
    SchoolShift,
    SchoolWorkingPattern,
    SubjectGroup,
    SubjectGroupItem,
    TeachingMedium,
)
from app.academics.models import (
    ACTIVE,
    ARCHIVED,
    CANCELLED,
    CLOSED,
    DRAFT,
    INACTIVE,
    AcademicCalendarEntry,
    AcademicClass,
    AcademicDepartment,
    AcademicLevel,
    AcademicSection,
    AcademicStream,
    AcademicYear,
)
from app.academics.service import _assert_config_mutable, _require_config
from app.organizations.models import ACTIVE as ORG_ACTIVE, Campus, Organization, School, SchoolCampusAssignment
from app.audit.events import tenant_event
from app.authz.access import lock_organization, resolve
from app.authz.context import AuthContext
from app.academics.curriculum_lineage import lineage_problems, require_no_new_problems
from app.errors import Conflict, InvalidInput, NotFound
from app.organizations.school_scope import enforce_school_context as _enforce_school_ctx, require_school as _require_school

RETIRED = "RETIRED"
_HHMM_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_CODE_RE = re.compile(r"^[A-Z0-9][A-Z0-9_-]{0,39}$")


def _clean_code(value: str, label: str) -> str:
    clean = value.strip().upper()
    if not _CODE_RE.fullmatch(clean):
        raise InvalidInput(f"{label} must be 1..40 alphanumeric/underscore/hyphen characters.")
    return clean


def _intervals_overlap(a_from: date, a_to: date | None, b_from: date, b_to: date | None) -> bool:
    if a_to is not None and a_to <= b_from:
        return False
    if b_to is not None and b_to <= a_from:
        return False
    return True


def _validate_hhmm(value: str, label: str) -> str:
    clean = value.strip()
    if not _HHMM_RE.fullmatch(clean):
        raise InvalidInput(f"{label} must be HH:MM (24-hour local time).")
    return clean


def _validate_weekdays(days: list[str], label: str) -> list[str]:
    if not days:
        raise InvalidInput(f"{label} must contain at least one weekday.")
    out: list[str] = []
    seen: set[str] = set()
    for d in days:
        code = d.strip().upper()
        if code not in VALID_WEEKDAYS:
            raise InvalidInput(f"Invalid weekday {d!r} in {label}.")
        if code not in seen:
            seen.add(code)
            out.append(code)
    return out


def _validate_campus_for_school(
    session: Session,
    organization_id: int,
    school_id: int,
    campus_id: int,
    effective_from: date,
    effective_to: date | None,
    *,
    written_at: datetime | None = None,
) -> None:
    campus = session.scalar(
        select(Campus).where(Campus.organization_id == organization_id, Campus.id == campus_id)
    )
    if campus is None or campus.status != ACTIVE:
        raise Conflict("Target Campus is inactive or retired.")
    assignments = list(
        session.scalars(
            select(SchoolCampusAssignment).where(
                SchoolCampusAssignment.organization_id == organization_id,
                SchoolCampusAssignment.school_id == school_id,
                SchoolCampusAssignment.campus_id == campus_id,
                SchoolCampusAssignment.status == ACTIVE,
            )
        ).all()
    )
    if not assignments:
        raise NotFound("Active School-Campus assignment not found for this Campus.")
    for a in assignments:
        if a.starts_on <= effective_from and (a.ends_on is None or (effective_to is not None and effective_to <= a.ends_on)):
            # A Campus draft written before this assignment was recorded belongs to an earlier one and
            # would never apply (L-6): refuse it rather than activate a record that does nothing.
            if written_at is not None and a.created_at > written_at:
                raise Conflict(
                    "This draft was written for an earlier School-Campus assignment."
                    " Withdraw it and create a new one."
                )
            return
    raise Conflict("Campus assignment effective dates do not cover the requested effective range.")


# ── SCH-027: a Campus pattern or shift belongs to one School-Campus assignment (L-6) ──────────

def _campus_assignments(session: Session, organization_id: int, school_id: int) -> list[SchoolCampusAssignment]:
    return list(
        session.scalars(
            select(SchoolCampusAssignment).where(
                SchoolCampusAssignment.organization_id == organization_id,
                SchoolCampusAssignment.school_id == school_id,
            )
        ).all()
    )


def campus_record_assignment(
    record: SchoolWorkingPattern | SchoolShift, assignments: list[SchoolCampusAssignment]
) -> SchoolCampusAssignment | None:
    """The assignment a Campus pattern or shift was set up under: the one that holds its first day and was
    already recorded when the record was written. A later, or re-recorded, assignment never inherits it.
    Active assignments of one Campus do not overlap, so there is at most one."""
    for a in assignments:
        if (
            a.status == ORG_ACTIVE
            and a.campus_id == record.campus_id
            and a.starts_on <= record.effective_from
            and (a.ends_on is None or record.effective_from < a.ends_on)
            and a.created_at <= record.created_at
        ):
            return a
    return None


def applies_at_campus(
    record: SchoolWorkingPattern | SchoolShift, assignments: list[SchoolCampusAssignment], target_date: date
) -> bool:
    """True for a School-wide record, and for a Campus record inside its own assignment period."""
    if record.campus_id is None:
        return True
    a = campus_record_assignment(record, assignments)
    return a is not None and a.starts_on <= target_date and (a.ends_on is None or target_date < a.ends_on)


def describe_campus_assignments(
    session: Session, organization_id: int, school_id: int, rows: list[SchoolWorkingPattern] | list[SchoolShift]
) -> None:
    """Attach, for reading only, where each Campus record stands against the Campus's assignments."""
    assignments = _campus_assignments(session, organization_id, school_id)
    school = _require_school(session, organization_id, school_id)
    today = _local_today(session, organization_id, school)
    for row in rows:
        assignment_id, state, ends_on, superseded = None, None, None, False
        if row.campus_id is not None:
            own = campus_record_assignment(row, assignments)
            if own is None:
                state = "NONE"
            else:
                assignment_id, ends_on = own.id, own.ends_on
                if ends_on is not None and ends_on <= today:
                    state = "ENDED"
                else:
                    state = "UPCOMING" if own.starts_on > today else "CURRENT"
            superseded = any(
                a.status == ORG_ACTIVE
                and a.campus_id == row.campus_id
                and a is not own
                and (a.ends_on is None or a.ends_on > today)
                and (own is None or a.starts_on > own.starts_on)
                for a in assignments
            )
        row.assignment_id = assignment_id
        row.assignment_state = state
        row.assignment_ends_on = ends_on
        row.superseded_by_reassignment = superseded


# ── SCH-023: Teaching Mediums & Academic Associations ──────────────────────────────────────


def list_teaching_mediums(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int
) -> list[TeachingMedium]:
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("academic.view", school_id)
    _require_school(session, organization_id, school_id, require_active=False)
    return list(
        session.scalars(
            select(TeachingMedium)
            .where(TeachingMedium.organization_id == organization_id, TeachingMedium.school_id == school_id)
            .order_by(TeachingMedium.is_default.desc(), TeachingMedium.name, TeachingMedium.id)
        ).all()
    )


def create_teaching_medium(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    *,
    medium_code: str,
    name: str,
    description: str | None = None,
    is_default: bool = False,
) -> TeachingMedium:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("academic.manage", school_id)
    _require_school(session, organization_id, school_id, require_active=True)

    code = _clean_code(medium_code, "medium_code")
    clean_name = name.strip()
    if not clean_name:
        raise InvalidInput("name is required.")

    existing = session.scalar(
        select(TeachingMedium.id).where(
            TeachingMedium.organization_id == organization_id,
            TeachingMedium.school_id == school_id,
            TeachingMedium.medium_code == code,
        )
    )
    if existing is not None:
        raise Conflict("medium_code already exists in this School.")

    if is_default:
        for peer in session.scalars(
            select(TeachingMedium)
            .where(
                TeachingMedium.organization_id == organization_id,
                TeachingMedium.school_id == school_id,
                TeachingMedium.is_default.is_(True),
            )
            .with_for_update()
        ).all():
            peer.is_default = False

    row = TeachingMedium(
        organization_id=organization_id,
        school_id=school_id,
        medium_code=code,
        name=clean_name,
        description=description.strip() if description else None,
        is_default=is_default,
        status=ACTIVE,
    )
    session.add(row)
    session.flush()
    tenant_event(
        session,
        ctx,
        "teaching_medium.created",
        row,
        changes={"medium_code": code, "is_default": is_default},
    )
    return row


def update_teaching_medium(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    medium_id: int,
    *,
    expected_row_version: int,
    name: str | None = None,
    description: str | None = None,
    is_default: bool | None = None,
    status: str | None = None,
) -> TeachingMedium:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("academic.manage", school_id)
    _require_school(session, organization_id, school_id, require_active=True)

    row = session.scalar(
        select(TeachingMedium)
        .where(
            TeachingMedium.organization_id == organization_id,
            TeachingMedium.school_id == school_id,
            TeachingMedium.id == medium_id,
        )
        .with_for_update()
    )
    if row is None:
        raise NotFound("Teaching medium not found.")
    if row.row_version != expected_row_version:
        raise Conflict("Teaching medium was modified concurrently.")

    if name is not None:
        clean_name = name.strip()
        if not clean_name:
            raise InvalidInput("name cannot be blank.")
        row.name = clean_name
    if description is not None:
        row.description = description.strip() or None
    if status is not None:
        clean_st = status.strip().upper()
        if clean_st not in (ACTIVE, INACTIVE, RETIRED):
            raise InvalidInput("status must be ACTIVE, INACTIVE, or RETIRED.")
        row.status = clean_st
        if clean_st != ACTIVE:
            row.is_default = False
    if is_default is True:
        if row.status != ACTIVE:
            raise Conflict("Only ACTIVE mediums can be set as default.")
        for peer in session.scalars(
            select(TeachingMedium)
            .where(
                TeachingMedium.organization_id == organization_id,
                TeachingMedium.school_id == school_id,
                TeachingMedium.id != row.id,
                TeachingMedium.is_default.is_(True),
            )
            .with_for_update()
        ).all():
            peer.is_default = False
        row.is_default = True
    elif is_default is False:
        row.is_default = False

    row.row_version += 1
    session.flush()
    tenant_event(
        session,
        ctx,
        "teaching_medium.updated",
        row,
        changes={"status": row.status, "is_default": row.is_default},
    )
    return row


def list_medium_assignments(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, config_id: int
) -> list[AcademicMediumAssignment]:
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("academic.view", school_id)
    _require_config(session, organization_id, school_id, config_id)
    return list(
        session.scalars(
            select(AcademicMediumAssignment)
            .where(
                AcademicMediumAssignment.organization_id == organization_id,
                AcademicMediumAssignment.school_id == school_id,
                AcademicMediumAssignment.config_id == config_id,
            )
            .order_by(AcademicMediumAssignment.is_primary.desc(), AcademicMediumAssignment.id)
        ).all()
    )


def create_medium_assignment(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    config_id: int,
    *,
    medium_id: int,
    target_kind: str,
    class_id: int | None = None,
    stream_id: int | None = None,
    section_id: int | None = None,
    is_primary: bool = True,
) -> AcademicMediumAssignment:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("academic.manage", school_id)
    _require_school(session, organization_id, school_id, require_active=True)

    cfg = _require_config(session, organization_id, school_id, config_id, for_update=True)
    _assert_config_mutable(cfg, structural=True)
    lineage = lineage_problems(session, cfg)

    kind = target_kind.strip().upper()
    if kind not in MEDIUM_TARGET_KINDS:
        raise InvalidInput("target_kind must be CONFIG, CLASS, STREAM, or SECTION.")

    medium = session.scalar(
        select(TeachingMedium).where(
            TeachingMedium.organization_id == organization_id,
            TeachingMedium.school_id == school_id,
            TeachingMedium.id == medium_id,
        )
    )
    if medium is None:
        raise NotFound("Teaching medium not found.")
    if medium.status != ACTIVE:
        raise Conflict("Only ACTIVE teaching mediums can be assigned.")

    if kind == "CONFIG":
        if any(x is not None for x in (class_id, stream_id, section_id)):
            raise InvalidInput("CONFIG assignment must not set class_id, stream_id, or section_id.")
    elif kind == "CLASS":
        if class_id is None or stream_id is not None or section_id is not None:
            raise InvalidInput("CLASS assignment requires class_id only.")
        if (
            session.scalar(
                select(AcademicClass.id).where(
                    AcademicClass.organization_id == organization_id,
                    AcademicClass.school_id == school_id,
                    AcademicClass.config_id == config_id,
                    AcademicClass.id == class_id,
                )
            )
            is None
        ):
            raise NotFound("Academic class not found in this configuration.")
    elif kind == "STREAM":
        if stream_id is None or class_id is not None or section_id is not None:
            raise InvalidInput("STREAM assignment requires stream_id only.")
        if (
            session.scalar(
                select(AcademicStream.id).where(
                    AcademicStream.organization_id == organization_id,
                    AcademicStream.school_id == school_id,
                    AcademicStream.config_id == config_id,
                    AcademicStream.id == stream_id,
                )
            )
            is None
        ):
            raise NotFound("Academic stream not found in this configuration.")
    else:
        if section_id is None or class_id is not None or stream_id is not None:
            raise InvalidInput("SECTION assignment requires section_id only.")
        if (
            session.scalar(
                select(AcademicSection.id).where(
                    AcademicSection.organization_id == organization_id,
                    AcademicSection.school_id == school_id,
                    AcademicSection.config_id == config_id,
                    AcademicSection.id == section_id,
                )
            )
            is None
        ):
            raise NotFound("Academic section not found in this configuration.")

    ref_id = 0 if kind == "CONFIG" else (class_id if kind == "CLASS" else (stream_id if kind == "STREAM" else section_id))
    prior = session.scalar(
        select(AcademicMediumAssignment)
        .where(
            AcademicMediumAssignment.organization_id == organization_id,
            AcademicMediumAssignment.school_id == school_id,
            AcademicMediumAssignment.config_id == config_id,
            AcademicMediumAssignment.target_kind == kind,
            AcademicMediumAssignment.target_ref_id == ref_id,
            AcademicMediumAssignment.medium_id == medium_id,
        )
        .with_for_update()
    )
    if prior is not None:
        if prior.status == ACTIVE:
            raise Conflict("Medium is already assigned to this target.")
        prior.status = ACTIVE
        prior.is_primary = is_primary
        prior.row_version += 1
        session.flush()
        tenant_event(
            session,
            ctx,
            "academic_medium_assignment.reactivated",
            prior,
            changes={"config_id": config_id, "target_kind": kind, "medium_id": medium_id},
        )
        require_no_new_problems(session, cfg, lineage)
        return prior

    row = AcademicMediumAssignment(
        organization_id=organization_id,
        school_id=school_id,
        config_id=config_id,
        medium_id=medium_id,
        medium_code_snapshot=medium.medium_code,
        medium_name_snapshot=medium.name,
        target_kind=kind,
        class_id=class_id,
        stream_id=stream_id,
        section_id=section_id,
        is_primary=is_primary,
        status=ACTIVE,
    )
    session.add(row)
    session.flush()
    tenant_event(
        session,
        ctx,
        "academic_medium_assignment.created",
        row,
        changes={"config_id": config_id, "target_kind": kind, "medium_id": medium_id},
    )
    require_no_new_problems(session, cfg, lineage)
    return row


def retire_medium_assignment(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    config_id: int,
    assignment_id: int,
    *,
    expected_row_version: int,
) -> AcademicMediumAssignment:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("academic.manage", school_id)
    _require_school(session, organization_id, school_id, require_active=True)

    cfg = _require_config(session, organization_id, school_id, config_id, for_update=True)
    _assert_config_mutable(cfg, structural=True)

    row = session.scalar(
        select(AcademicMediumAssignment)
        .where(
            AcademicMediumAssignment.organization_id == organization_id,
            AcademicMediumAssignment.school_id == school_id,
            AcademicMediumAssignment.config_id == config_id,
            AcademicMediumAssignment.id == assignment_id,
        )
        .with_for_update()
    )
    if row is None:
        raise NotFound("Medium assignment not found.")
    if row.row_version != expected_row_version:
        raise Conflict("Medium assignment was modified concurrently.")
    row.status = RETIRED
    row.row_version += 1
    session.flush()
    tenant_event(
        session,
        ctx,
        "academic_medium_assignment.retired",
        row,
        changes={"status": RETIRED},
    )
    return row


def _resolved_medium_view(
    med: TeachingMedium,
    assignment: AcademicMediumAssignment,
    *,
    use_snapshot: bool,
) -> Any:
    """Return a TeachingMedium-compatible object preserving historical snapshots when locked."""
    if not use_snapshot:
        return med
    return SimpleNamespace(
        id=med.id,
        organization_id=med.organization_id,
        school_id=med.school_id,
        medium_code=assignment.medium_code_snapshot or med.medium_code,
        name=assignment.medium_name_snapshot or med.name,
        is_default=med.is_default,
        status=med.status,
        row_version=med.row_version,
        created_at=med.created_at,
        updated_at=med.updated_at,
    )


def resolve_effective_mediums(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    config_id: int,
    *,
    class_id: int | None = None,
    stream_id: int | None = None,
    section_id: int | None = None,
) -> dict[str, Any]:
    """Deterministic medium resolution: SECTION -> STREAM -> CLASS -> CONFIG -> SCHOOL_DEFAULT."""
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("academic.view", school_id)
    cfg = _require_config(session, organization_id, school_id, config_id)
    use_snapshot = bool(cfg.is_locked_for_history) or cfg.status == ARCHIVED

    if class_id is not None:
        if (
            session.scalar(
                select(AcademicClass.id).where(
                    AcademicClass.organization_id == organization_id,
                    AcademicClass.school_id == school_id,
                    AcademicClass.config_id == config_id,
                    AcademicClass.id == class_id,
                )
            )
            is None
        ):
            raise NotFound("Academic class not found in this configuration.")

    if stream_id is not None:
        if (
            session.scalar(
                select(AcademicStream.id).where(
                    AcademicStream.organization_id == organization_id,
                    AcademicStream.school_id == school_id,
                    AcademicStream.config_id == config_id,
                    AcademicStream.id == stream_id,
                )
            )
            is None
        ):
            raise NotFound("Academic stream not found in this configuration.")

    if section_id is not None:
        sec = session.scalar(
            select(AcademicSection).where(
                AcademicSection.organization_id == organization_id,
                AcademicSection.school_id == school_id,
                AcademicSection.config_id == config_id,
                AcademicSection.id == section_id,
            )
        )
        if sec is None:
            raise NotFound("Academic section not found in this configuration.")
        if class_id is not None and class_id != sec.class_id:
            raise InvalidInput("section_id does not belong to the specified class_id.")
        if stream_id is not None and stream_id != sec.stream_id:
            raise InvalidInput("section_id does not belong to the specified stream_id.")
        class_id = class_id or sec.class_id
        stream_id = stream_id or sec.stream_id

    assignments = list(
        session.scalars(
            select(AcademicMediumAssignment).where(
                AcademicMediumAssignment.organization_id == organization_id,
                AcademicMediumAssignment.school_id == school_id,
                AcademicMediumAssignment.config_id == config_id,
                AcademicMediumAssignment.status == ACTIVE,
            )
        ).all()
    )

    def _for_target(kind: str, ref_id: int) -> list[AcademicMediumAssignment]:
        return sorted(
            [a for a in assignments if a.target_kind == kind and a.target_ref_id == ref_id],
            key=lambda a: (not a.is_primary, a.id),
        )

    candidates: list[tuple[str, list[AcademicMediumAssignment]]] = []
    if section_id is not None:
        candidates.append(("SECTION", _for_target("SECTION", section_id)))
    if stream_id is not None:
        candidates.append(("STREAM", _for_target("STREAM", stream_id)))
    if class_id is not None:
        candidates.append(("CLASS", _for_target("CLASS", class_id)))
    candidates.append(("CONFIG", _for_target("CONFIG", 0)))

    for source_level, matches in candidates:
        if matches:
            meds = {
                m.id: m
                for m in session.scalars(
                    select(TeachingMedium).where(
                        TeachingMedium.organization_id == organization_id,
                        TeachingMedium.school_id == school_id,
                        TeachingMedium.id.in_([a.medium_id for a in matches]),
                    )
                ).all()
            }
            return {
                "source_level": source_level,
                "mediums": [
                    _resolved_medium_view(meds[a.medium_id], a, use_snapshot=use_snapshot)
                    for a in matches
                    if a.medium_id in meds
                ],
            }

    if use_snapshot:
        # Locked/archived configs without an explicit assignment do not inherit mutable future defaults.
        return {"source_level": "NONE", "mediums": []}

    default_med = session.scalar(
        select(TeachingMedium).where(
            TeachingMedium.organization_id == organization_id,
            TeachingMedium.school_id == school_id,
            TeachingMedium.is_default.is_(True),
            TeachingMedium.status == ACTIVE,
        )
    )
    if default_med is not None:
        return {"source_level": "SCHOOL_DEFAULT", "mediums": [default_med]}
    return {"source_level": "NONE", "mediums": []}


# ── SCH-024: Subject Master, Curriculum Offerings & Subject Groups ─────────────────────────


def list_subjects(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int
) -> list[AcademicSubject]:
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("academic.view", school_id)
    _require_school(session, organization_id, school_id, require_active=False)
    return list(
        session.scalars(
            select(AcademicSubject)
            .where(AcademicSubject.organization_id == organization_id, AcademicSubject.school_id == school_id)
            .order_by(AcademicSubject.subject_code, AcademicSubject.id)
        ).all()
    )


def create_subject(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    *,
    subject_code: str,
    name: str,
    category: str = "CORE",
    description: str | None = None,
    department_id: int | None = None,
) -> AcademicSubject:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("academic.manage", school_id)
    _require_school(session, organization_id, school_id, require_active=True)

    code = _clean_code(subject_code, "subject_code")
    clean_name = name.strip()
    if not clean_name:
        raise InvalidInput("name is required.")
    clean_cat = category.strip().upper()
    if clean_cat not in SUBJECT_CATEGORIES:
        raise InvalidInput("Invalid subject category.")

    if department_id is not None:
        dept = session.scalar(
            select(AcademicDepartment).where(
                AcademicDepartment.organization_id == organization_id,
                AcademicDepartment.school_id == school_id,
                AcademicDepartment.id == department_id,
            )
        )
        if dept is None:
            raise NotFound("Academic department not found in this School.")
        if dept.status != ACTIVE:
            raise Conflict("Inactive department cannot be assigned to a new subject.")

    if (
        session.scalar(
            select(AcademicSubject.id).where(
                AcademicSubject.organization_id == organization_id,
                AcademicSubject.school_id == school_id,
                AcademicSubject.subject_code == code,
            )
        )
        is not None
    ):
        raise Conflict("subject_code already exists in this School.")

    row = AcademicSubject(
        organization_id=organization_id,
        school_id=school_id,
        subject_code=code,
        name=clean_name,
        category=clean_cat,
        description=description.strip() if description else None,
        department_id=department_id,
        status=ACTIVE,
    )
    session.add(row)
    session.flush()
    tenant_event(
        session,
        ctx,
        "academic_subject.created",
        row,
        changes={"subject_code": code, "category": clean_cat},
    )
    return row


def update_subject(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    subject_id: int,
    *,
    expected_row_version: int,
    name: str | None = None,
    category: str | None = None,
    description: str | None = None,
    department_id: int | None = None,
    status: str | None = None,
) -> AcademicSubject:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("academic.manage", school_id)
    _require_school(session, organization_id, school_id, require_active=True)

    row = session.scalar(
        select(AcademicSubject)
        .where(
            AcademicSubject.organization_id == organization_id,
            AcademicSubject.school_id == school_id,
            AcademicSubject.id == subject_id,
        )
        .with_for_update()
    )
    if row is None:
        raise NotFound("Academic subject not found.")
    if row.row_version != expected_row_version:
        raise Conflict("Academic subject was modified concurrently.")

    if name is not None:
        clean_name = name.strip()
        if not clean_name:
            raise InvalidInput("name cannot be blank.")
        row.name = clean_name
    if category is not None:
        clean_cat = category.strip().upper()
        if clean_cat not in SUBJECT_CATEGORIES:
            raise InvalidInput("Invalid subject category.")
        row.category = clean_cat
    if description is not None:
        row.description = description.strip() or None
    if department_id is not None:
        dept = session.scalar(
            select(AcademicDepartment).where(
                AcademicDepartment.organization_id == organization_id,
                AcademicDepartment.school_id == school_id,
                AcademicDepartment.id == department_id,
            )
        )
        if dept is None:
            raise NotFound("Academic department not found in this School.")
        row.department_id = department_id
    if status is not None:
        clean_st = status.strip().upper()
        if clean_st not in (ACTIVE, INACTIVE, RETIRED):
            raise InvalidInput("status must be ACTIVE, INACTIVE, or RETIRED.")
        row.status = clean_st

    row.row_version += 1
    session.flush()
    tenant_event(
        session,
        ctx,
        "academic_subject.updated",
        row,
        changes={"name": row.name, "status": row.status},
    )
    return row


def _class_level_id(session: Session, class_id: int) -> int | None:
    return session.scalar(select(AcademicClass.level_id).where(AcademicClass.id == class_id))


def list_curriculum_offerings(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, config_id: int
) -> list[CurriculumOffering]:
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("academic.view", school_id)
    _require_config(session, organization_id, school_id, config_id)
    return list(
        session.scalars(
            select(CurriculumOffering)
            .where(
                CurriculumOffering.organization_id == organization_id,
                CurriculumOffering.school_id == school_id,
                CurriculumOffering.config_id == config_id,
            )
            .order_by(CurriculumOffering.display_order, CurriculumOffering.id)
        ).all()
    )


def create_curriculum_offering(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    config_id: int,
    *,
    subject_id: int,
    level_id: int | None = None,
    class_id: int | None = None,
    stream_id: int | None = None,
    section_id: int | None = None,
    offering_type: str = "MANDATORY",
    display_order: int = 1,
) -> CurriculumOffering:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("academic.manage", school_id)
    _require_school(session, organization_id, school_id, require_active=True)

    cfg = _require_config(session, organization_id, school_id, config_id, for_update=True)
    _assert_config_mutable(cfg, structural=True)
    lineage = lineage_problems(session, cfg)

    clean_type = offering_type.strip().upper()
    if clean_type not in OFFERING_TYPES:
        raise InvalidInput("offering_type must be MANDATORY or ELECTIVE.")

    subj = session.scalar(
        select(AcademicSubject).where(
            AcademicSubject.organization_id == organization_id,
            AcademicSubject.school_id == school_id,
            AcademicSubject.id == subject_id,
        )
    )
    if subj is None:
        raise NotFound("Academic subject not found in this School.")
    if subj.status != ACTIVE:
        raise Conflict("Only ACTIVE subjects can be added to curriculum offerings.")

    if level_id is not None and (
        session.scalar(
            select(AcademicLevel.id).where(
                AcademicLevel.organization_id == organization_id,
                AcademicLevel.school_id == school_id,
                AcademicLevel.config_id == config_id,
                AcademicLevel.id == level_id,
            )
        )
        is None
    ):
        raise NotFound("Academic level not found in this configuration.")

    if class_id is not None:
        cls_row = session.scalar(
            select(AcademicClass).where(
                AcademicClass.organization_id == organization_id,
                AcademicClass.school_id == school_id,
                AcademicClass.config_id == config_id,
                AcademicClass.id == class_id,
            )
        )
        if cls_row is None:
            raise NotFound("Academic class not found in this configuration.")
        if stream_id is not None and not cls_row.allows_streams:
            raise InvalidInput("Target class does not allow streams.")
        if level_id is not None and cls_row.level_id != level_id:
            raise InvalidInput("Class does not belong to the specified academic level.")

    if stream_id is not None and (
        session.scalar(
            select(AcademicStream.id).where(
                AcademicStream.organization_id == organization_id,
                AcademicStream.school_id == school_id,
                AcademicStream.config_id == config_id,
                AcademicStream.id == stream_id,
            )
        )
        is None
    ):
        raise NotFound("Academic stream not found in this configuration.")

    if section_id is not None:
        sec_row = session.scalar(
            select(AcademicSection).where(
                AcademicSection.organization_id == organization_id,
                AcademicSection.school_id == school_id,
                AcademicSection.config_id == config_id,
                AcademicSection.id == section_id,
            )
        )
        if sec_row is None:
            raise NotFound("Academic section not found in this configuration.")
        if class_id is not None and sec_row.class_id != class_id:
            raise InvalidInput("Section does not belong to the specified class.")
        if stream_id is not None and sec_row.stream_id != stream_id:
            raise InvalidInput("Section does not match the specified stream.")
        if level_id is not None and _class_level_id(session, sec_row.class_id) != level_id:
            raise InvalidInput("Section does not belong to the specified academic level.")

    target_key = f"{level_id or 0}:{class_id or 0}:{stream_id or 0}:{section_id or 0}"
    prior = session.scalar(
        select(CurriculumOffering)
        .where(
            CurriculumOffering.organization_id == organization_id,
            CurriculumOffering.school_id == school_id,
            CurriculumOffering.config_id == config_id,
            CurriculumOffering.subject_id == subject_id,
            CurriculumOffering.scope_target_key == target_key,
        )
        .with_for_update()
    )
    if prior is not None:
        if prior.status == ACTIVE:
            raise Conflict("Duplicate curriculum offering for this subject and target scope.")
        # Only a mutable (never locked) configuration reaches here, so no history is rewritten.
        prior.status = ACTIVE
        prior.offering_type = clean_type
        prior.display_order = max(1, display_order)
        prior.row_version += 1
        session.flush()
        tenant_event(
            session,
            ctx,
            "curriculum_offering.reactivated",
            prior,
            changes={"config_id": config_id, "subject_id": subj.id, "offering_type": clean_type},
        )
        require_no_new_problems(session, cfg, lineage)
        return prior

    row = CurriculumOffering(
        organization_id=organization_id,
        school_id=school_id,
        config_id=config_id,
        subject_id=subj.id,
        subject_code_snapshot=subj.subject_code,
        subject_name_snapshot=subj.name,
        level_id=level_id,
        class_id=class_id,
        stream_id=stream_id,
        section_id=section_id,
        offering_type=clean_type,
        display_order=max(1, display_order),
        status=ACTIVE,
    )
    session.add(row)
    session.flush()
    tenant_event(
        session,
        ctx,
        "curriculum_offering.created",
        row,
        changes={"config_id": config_id, "subject_id": subj.id, "offering_type": clean_type},
    )
    require_no_new_problems(session, cfg, lineage)
    return row


def update_curriculum_offering(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    config_id: int,
    offering_id: int,
    *,
    offering_type: str | None = None,
    display_order: int | None = None,
    expected_row_version: int,
) -> CurriculumOffering:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("academic.manage", school_id)
    _require_school(session, organization_id, school_id, require_active=True)

    cfg = _require_config(session, organization_id, school_id, config_id, for_update=True)
    _assert_config_mutable(cfg, structural=True)

    row = session.scalar(
        select(CurriculumOffering)
        .where(
            CurriculumOffering.organization_id == organization_id,
            CurriculumOffering.school_id == school_id,
            CurriculumOffering.config_id == config_id,
            CurriculumOffering.id == offering_id,
        )
        .with_for_update()
    )
    if row is None:
        raise NotFound("Curriculum offering not found.")
    if row.row_version != expected_row_version:
        raise Conflict("Curriculum offering was modified concurrently.")
    if row.status != ACTIVE:
        raise Conflict("Retired curriculum offerings cannot be updated.")

    changes: dict[str, Any] = {}
    if offering_type is not None:
        clean_type = offering_type.strip().upper()
        if clean_type not in OFFERING_TYPES:
            raise InvalidInput("offering_type must be MANDATORY or ELECTIVE.")
        if clean_type == "ELECTIVE" and row.offering_type != "ELECTIVE":
            in_mandatory_set = session.scalar(
                select(SubjectGroupItem.id)
                .join(SubjectGroup, SubjectGroup.id == SubjectGroupItem.group_id)
                .where(
                    SubjectGroupItem.offering_id == row.id,
                    SubjectGroupItem.status == ACTIVE,
                    SubjectGroup.status == ACTIVE,
                    SubjectGroup.group_kind == "MANDATORY_SET",
                )
            )
            if in_mandatory_set is not None:
                raise Conflict("Offering belongs to an active MANDATORY_SET subject group and cannot become ELECTIVE.")
        row.offering_type = clean_type
        changes["offering_type"] = clean_type
    if display_order is not None:
        row.display_order = max(1, display_order)
        changes["display_order"] = row.display_order

    row.row_version += 1
    session.flush()
    tenant_event(
        session,
        ctx,
        "curriculum_offering.updated",
        row,
        changes=changes,
    )
    return row


def retire_curriculum_offering(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    config_id: int,
    offering_id: int,
    *,
    expected_row_version: int,
) -> CurriculumOffering:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("academic.manage", school_id)
    _require_school(session, organization_id, school_id, require_active=True)

    cfg = _require_config(session, organization_id, school_id, config_id, for_update=True)
    _assert_config_mutable(cfg, structural=True)

    row = session.scalar(
        select(CurriculumOffering)
        .where(
            CurriculumOffering.organization_id == organization_id,
            CurriculumOffering.school_id == school_id,
            CurriculumOffering.config_id == config_id,
            CurriculumOffering.id == offering_id,
        )
        .with_for_update()
    )
    if row is None:
        raise NotFound("Curriculum offering not found.")
    if row.row_version != expected_row_version:
        raise Conflict("Curriculum offering was modified concurrently.")

    linked_items = list(
        session.scalars(
            select(SubjectGroupItem)
            .where(
                SubjectGroupItem.organization_id == organization_id,
                SubjectGroupItem.school_id == school_id,
                SubjectGroupItem.config_id == config_id,
                SubjectGroupItem.offering_id == row.id,
                SubjectGroupItem.status == ACTIVE,
            )
            .with_for_update()
        ).all()
    )
    for item in linked_items:
        grp = session.scalar(
            select(SubjectGroup).where(SubjectGroup.id == item.group_id).with_for_update()
        )
        if grp is not None and grp.status == ACTIVE and cfg.status == ACTIVE:
            active_count = session.scalar(
                select(func.count(SubjectGroupItem.id)).where(
                    SubjectGroupItem.group_id == grp.id,
                    SubjectGroupItem.status == ACTIVE,
                )
            ) or 0
            if (active_count - 1) < grp.min_select:
                raise Conflict(
                    f"Cannot retire offering because active subject group '{grp.group_code}' requires at least {grp.min_select} active item(s)."
                )
        item.status = RETIRED

    row.status = RETIRED
    row.row_version += 1
    session.flush()
    tenant_event(
        session,
        ctx,
        "curriculum_offering.retired",
        row,
        changes={"status": RETIRED},
    )
    return row


def list_subject_groups(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, config_id: int
) -> list[SubjectGroup]:
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("academic.view", school_id)
    _require_config(session, organization_id, school_id, config_id)
    return list(
        session.scalars(
            select(SubjectGroup)
            .where(
                SubjectGroup.organization_id == organization_id,
                SubjectGroup.school_id == school_id,
                SubjectGroup.config_id == config_id,
            )
            .order_by(SubjectGroup.display_order, SubjectGroup.id)
        ).all()
    )


def subject_group_members(
    session: Session, organization_id: int, school_id: int, config_id: int, group_ids: list[int]
) -> dict[int, list[SubjectGroupItem]]:
    """ACTIVE members of the given groups, in one query. The caller has already authorized
    the configuration the groups belong to."""
    members: dict[int, list[SubjectGroupItem]] = {group_id: [] for group_id in group_ids}
    if group_ids:
        for item in session.scalars(
            select(SubjectGroupItem)
            .where(
                SubjectGroupItem.organization_id == organization_id,
                SubjectGroupItem.school_id == school_id,
                SubjectGroupItem.config_id == config_id,
                SubjectGroupItem.group_id.in_(group_ids),
                SubjectGroupItem.status == ACTIVE,
            )
            .order_by(SubjectGroupItem.display_order, SubjectGroupItem.id)
        ):
            members[item.group_id].append(item)
    return members


def create_subject_group(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    config_id: int,
    *,
    group_code: str,
    name: str,
    group_kind: str = "ELECTIVE_GROUP",
    class_id: int | None = None,
    stream_id: int | None = None,
    min_select: int = 1,
    max_select: int = 1,
    display_order: int = 1,
) -> SubjectGroup:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("academic.manage", school_id)
    _require_school(session, organization_id, school_id, require_active=True)

    cfg = _require_config(session, organization_id, school_id, config_id, for_update=True)
    _assert_config_mutable(cfg, structural=True)
    lineage = lineage_problems(session, cfg)

    code = _clean_code(group_code, "group_code")
    clean_name = name.strip()
    if not clean_name:
        raise InvalidInput("name is required.")
    kind = group_kind.strip().upper()
    if kind not in GROUP_KINDS:
        raise InvalidInput("group_kind must be MANDATORY_SET or ELECTIVE_GROUP.")
    if min_select < 0 or max_select < 1 or max_select < min_select:
        raise InvalidInput("Invalid min_select / max_select bounds.")

    if class_id is not None:
        cls_row = session.scalar(
            select(AcademicClass).where(
                AcademicClass.organization_id == organization_id,
                AcademicClass.school_id == school_id,
                AcademicClass.config_id == config_id,
                AcademicClass.id == class_id,
            )
        )
        if cls_row is None:
            raise NotFound("Academic class not found in this configuration.")
        if stream_id is not None and not cls_row.allows_streams:
            raise InvalidInput("Target class does not allow streams.")

    if stream_id is not None and (
        session.scalar(
            select(AcademicStream.id).where(
                AcademicStream.organization_id == organization_id,
                AcademicStream.school_id == school_id,
                AcademicStream.config_id == config_id,
                AcademicStream.id == stream_id,
            )
        )
        is None
    ):
        raise NotFound("Academic stream not found in this configuration.")

    prior = session.scalar(
        select(SubjectGroup)
        .where(
            SubjectGroup.organization_id == organization_id,
            SubjectGroup.school_id == school_id,
            SubjectGroup.config_id == config_id,
            SubjectGroup.group_code == code,
        )
        .with_for_update()
    )
    if prior is not None:
        if prior.status == ACTIVE:
            raise Conflict("group_code already exists in this configuration.")
        if (prior.group_kind, prior.class_id, prior.stream_id) != (kind, class_id, stream_id):
            raise Conflict(
                "This group_code belongs to a retired group with a different kind or target; "
                "reuse it with the same kind, class and stream, or choose another code."
            )
        for item in session.scalars(
            select(SubjectGroupItem)
            .where(SubjectGroupItem.group_id == prior.id, SubjectGroupItem.status == ACTIVE)
            .with_for_update()
        ).all():
            item.status = RETIRED
        prior.status = ACTIVE
        prior.name = clean_name
        prior.min_select = min_select
        prior.max_select = max_select
        prior.display_order = max(1, display_order)
        prior.row_version += 1
        session.flush()
        tenant_event(
            session,
            ctx,
            "subject_group.reactivated",
            prior,
            changes={"config_id": config_id, "group_code": code},
        )
        require_no_new_problems(session, cfg, lineage)
        return prior

    row = SubjectGroup(
        organization_id=organization_id,
        school_id=school_id,
        config_id=config_id,
        group_code=code,
        name=clean_name,
        group_kind=kind,
        class_id=class_id,
        stream_id=stream_id,
        min_select=min_select,
        max_select=max_select,
        display_order=max(1, display_order),
        status=ACTIVE,
    )
    session.add(row)
    session.flush()
    tenant_event(
        session,
        ctx,
        "subject_group.created",
        row,
        changes={"config_id": config_id, "group_code": code, "group_kind": kind},
    )
    require_no_new_problems(session, cfg, lineage)
    return row


def add_subject_group_item(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    config_id: int,
    group_id: int,
    *,
    offering_id: int,
    display_order: int = 1,
) -> SubjectGroupItem:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("academic.manage", school_id)
    _require_school(session, organization_id, school_id, require_active=True)

    cfg = _require_config(session, organization_id, school_id, config_id, for_update=True)
    _assert_config_mutable(cfg, structural=True)
    lineage = lineage_problems(session, cfg)

    grp = session.scalar(
        select(SubjectGroup).where(
            SubjectGroup.organization_id == organization_id,
            SubjectGroup.school_id == school_id,
            SubjectGroup.config_id == config_id,
            SubjectGroup.id == group_id,
        )
    )
    if grp is None:
        raise NotFound("Subject group not found in this configuration.")
    if grp.status != ACTIVE:
        raise Conflict("Subject group is retired.")

    off = session.scalar(
        select(CurriculumOffering).where(
            CurriculumOffering.organization_id == organization_id,
            CurriculumOffering.school_id == school_id,
            CurriculumOffering.config_id == config_id,
            CurriculumOffering.id == offering_id,
        )
    )
    if off is None:
        raise NotFound("Curriculum offering not found in this configuration.")
    if off.status != ACTIVE:
        raise Conflict("Retired offering cannot be added to a subject group.")
    # F-31: a section- or level-scoped offering still belongs to a class, stream and level.
    section = session.get(AcademicSection, off.section_id) if off.section_id is not None else None
    off_class = off.class_id if off.class_id is not None else (section.class_id if section else None)
    off_stream = off.stream_id if off.stream_id is not None else (section.stream_id if section else None)
    if grp.class_id is not None:
        if off_class is not None and grp.class_id != off_class:
            raise InvalidInput("Offering class does not match subject group class.")
        if off.level_id is not None and _class_level_id(session, grp.class_id) != off.level_id:
            raise InvalidInput("Offering academic level does not match subject group class.")
    if grp.stream_id is not None and off_stream is not None and grp.stream_id != off_stream:
        raise InvalidInput("Offering stream does not match subject group stream.")
    if grp.group_kind == "MANDATORY_SET" and off.offering_type != "MANDATORY":
        raise InvalidInput("MANDATORY_SET group requires MANDATORY offerings.")

    existing_item = session.scalar(
        select(SubjectGroupItem)
        .where(
            SubjectGroupItem.organization_id == organization_id,
            SubjectGroupItem.school_id == school_id,
            SubjectGroupItem.config_id == config_id,
            SubjectGroupItem.group_id == group_id,
            SubjectGroupItem.offering_id == offering_id,
        )
        .with_for_update()
    )
    if existing_item is not None:
        if existing_item.status == ACTIVE:
            raise Conflict("Offering is already in this subject group.")
        existing_item.status = ACTIVE
        existing_item.display_order = max(1, display_order)
        session.flush()
        tenant_event(
            session,
            ctx,
            "subject_group_item.added",
            existing_item,
            changes={"group_id": group_id, "offering_id": offering_id, "reactivated": True},
        )
        require_no_new_problems(session, cfg, lineage)
        return existing_item

    row = SubjectGroupItem(
        organization_id=organization_id,
        school_id=school_id,
        config_id=config_id,
        group_id=group_id,
        offering_id=offering_id,
        display_order=max(1, display_order),
        status=ACTIVE,
    )
    session.add(row)
    session.flush()
    tenant_event(
        session,
        ctx,
        "subject_group_item.added",
        row,
        changes={"group_id": group_id, "offering_id": offering_id},
    )
    require_no_new_problems(session, cfg, lineage)
    return row


def update_subject_group(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    config_id: int,
    group_id: int,
    *,
    name: str | None = None,
    min_select: int | None = None,
    max_select: int | None = None,
    display_order: int | None = None,
    expected_row_version: int,
) -> SubjectGroup:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("academic.manage", school_id)
    _require_school(session, organization_id, school_id, require_active=True)

    cfg = _require_config(session, organization_id, school_id, config_id, for_update=True)
    _assert_config_mutable(cfg, structural=True)

    row = session.scalar(
        select(SubjectGroup)
        .where(
            SubjectGroup.organization_id == organization_id,
            SubjectGroup.school_id == school_id,
            SubjectGroup.config_id == config_id,
            SubjectGroup.id == group_id,
        )
        .with_for_update()
    )
    if row is None:
        raise NotFound("Subject group not found in this configuration.")
    if row.row_version != expected_row_version:
        raise Conflict("Subject group was modified concurrently.")
    if row.status != ACTIVE:
        raise Conflict("Retired subject groups cannot be updated.")

    new_min = row.min_select if min_select is None else min_select
    new_max = row.max_select if max_select is None else max_select
    if new_min < 0 or new_max < 1 or new_max < new_min:
        raise InvalidInput("Invalid min_select / max_select bounds.")

    if cfg.status == ACTIVE and new_min > 0:
        active_count = session.scalar(
            select(func.count(SubjectGroupItem.id)).where(
                SubjectGroupItem.group_id == row.id,
                SubjectGroupItem.status == ACTIVE,
            )
        ) or 0
        if active_count < new_min:
            raise Conflict("Active subject group cannot set min_select higher than its active item count.")

    changes: dict[str, Any] = {}
    if name is not None:
        clean_name = name.strip()
        if not clean_name:
            raise InvalidInput("name cannot be blank.")
        row.name = clean_name
        changes["name"] = clean_name
    if min_select is not None:
        row.min_select = new_min
        changes["min_select"] = new_min
    if max_select is not None:
        row.max_select = new_max
        changes["max_select"] = new_max
    if display_order is not None:
        row.display_order = max(1, display_order)
        changes["display_order"] = row.display_order

    row.row_version += 1
    session.flush()
    tenant_event(session, ctx, "subject_group.updated", row, changes=changes)
    return row


def retire_subject_group(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    config_id: int,
    group_id: int,
    *,
    expected_row_version: int,
) -> SubjectGroup:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("academic.manage", school_id)
    _require_school(session, organization_id, school_id, require_active=True)

    cfg = _require_config(session, organization_id, school_id, config_id, for_update=True)
    _assert_config_mutable(cfg, structural=True)

    row = session.scalar(
        select(SubjectGroup)
        .where(
            SubjectGroup.organization_id == organization_id,
            SubjectGroup.school_id == school_id,
            SubjectGroup.config_id == config_id,
            SubjectGroup.id == group_id,
        )
        .with_for_update()
    )
    if row is None:
        raise NotFound("Subject group not found in this configuration.")
    if row.row_version != expected_row_version:
        raise Conflict("Subject group was modified concurrently.")
    row.status = RETIRED
    row.row_version += 1
    session.flush()
    tenant_event(session, ctx, "subject_group.retired", row, changes={"status": RETIRED})
    return row


def retire_subject_group_item(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    config_id: int,
    group_id: int,
    item_id: int,
) -> SubjectGroupItem:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("academic.manage", school_id)
    _require_school(session, organization_id, school_id, require_active=True)

    cfg = _require_config(session, organization_id, school_id, config_id, for_update=True)
    _assert_config_mutable(cfg, structural=True)

    grp = session.scalar(
        select(SubjectGroup)
        .where(
            SubjectGroup.organization_id == organization_id,
            SubjectGroup.school_id == school_id,
            SubjectGroup.config_id == config_id,
            SubjectGroup.id == group_id,
        )
        .with_for_update()
    )
    if grp is None:
        raise NotFound("Subject group not found in this configuration.")

    item = session.scalar(
        select(SubjectGroupItem)
        .where(
            SubjectGroupItem.organization_id == organization_id,
            SubjectGroupItem.school_id == school_id,
            SubjectGroupItem.config_id == config_id,
            SubjectGroupItem.group_id == group_id,
            SubjectGroupItem.id == item_id,
        )
        .with_for_update()
    )
    if item is None:
        raise NotFound("Subject group item not found.")
    if item.status != ACTIVE:
        raise Conflict("Subject group item is already retired.")

    if cfg.status == ACTIVE and grp.status == ACTIVE:
        active_count = session.scalar(
            select(func.count(SubjectGroupItem.id)).where(
                SubjectGroupItem.group_id == grp.id,
                SubjectGroupItem.status == ACTIVE,
            )
        ) or 0
        if (active_count - 1) < grp.min_select:
            raise Conflict(
                f"Cannot remove item because active subject group '{grp.group_code}' requires at least {grp.min_select} active item(s)."
            )

    item.status = RETIRED
    session.flush()
    tenant_event(
        session,
        ctx,
        "subject_group_item.retired",
        item,
        changes={"group_id": group_id, "offering_id": item.offering_id, "status": RETIRED},
    )
    return item


# ── SCH-027: Working Patterns, School Shifts & Effective Working-Day Resolution ─────────────


def _validate_pattern_rules(
    pattern_type: str,
    weekdays: list[str],
    anchor_date: date | None,
    alternate_weekdays: list[str] | None,
    week_of_month_rules: dict[str, list[int]] | None,
) -> tuple[list[str], list[str] | None, dict[str, list[int]] | None]:
    clean_days = _validate_weekdays(weekdays, "weekdays")
    if pattern_type == "WEEKLY":
        return clean_days, None, None
    if pattern_type == "ALTERNATING_WEEKS":
        if anchor_date is None or alternate_weekdays is None:
            raise InvalidInput("ALTERNATING_WEEKS requires anchor_date and alternate_weekdays.")
        return clean_days, _validate_weekdays(alternate_weekdays, "alternate_weekdays"), None
    if pattern_type == "WEEK_OF_MONTH":
        if not week_of_month_rules:
            raise InvalidInput("WEEK_OF_MONTH requires week_of_month_rules.")
        norm_rules: dict[str, list[int]] = {}
        for wd, occs in week_of_month_rules.items():
            code = wd.strip().upper()
            if code not in VALID_WEEKDAYS:
                raise InvalidInput(f"Invalid weekday {wd!r} in week_of_month_rules.")
            if not occs or any(not isinstance(o, int) or o < 1 or o > 5 for o in occs):
                raise InvalidInput("week_of_month_rules occurrences must be integers 1..5.")
            norm_rules[code] = sorted(set(occs))
        return clean_days, None, norm_rules
    raise InvalidInput("pattern_type must be WEEKLY, ALTERNATING_WEEKS, or WEEK_OF_MONTH.")


# Records that govern (or governed) the dates of their period. DRAFT never governed; CANCELLED was
# withdrawn before taking effect; RETIRED is end-dated at retirement (F-12).
OPERATIONAL_HISTORY = (ACTIVE, RETIRED)


def _local_today(session: Session, organization_id: int, school: School) -> date:
    org = session.get(Organization, organization_id)
    return datetime.now(ZoneInfo(school.timezone or (org.timezone if org is not None else "Asia/Kolkata"))).date()


def _validate_pattern_year(
    session: Session,
    organization_id: int,
    school_id: int,
    academic_year_id: int | None,
    effective_from: date,
    effective_to: date | None,
    *,
    historical: bool = False,
) -> None:
    """F-13: a year-specific pattern must belong to an open year and fit its bounds (exclusive end).

    A historical record instead belongs to a year that actually took effect (it was activated), which
    may since have been closed or archived; a year that never took effect has no history to record.
    """
    if academic_year_id is None:
        return
    yr = session.scalar(
        select(AcademicYear).where(
            AcademicYear.organization_id == organization_id,
            AcademicYear.school_id == school_id,
            AcademicYear.id == academic_year_id,
        )
    )
    if yr is None:
        raise NotFound("Academic year not found in this School.")
    if historical:
        if yr.activated_at is None:
            raise Conflict("A historical working pattern needs an academic year that took effect.")
    elif yr.status in (CLOSED, ARCHIVED):
        raise Conflict("Cannot associate a working pattern with a closed or archived academic year.")
    if effective_from < yr.starts_on or effective_from > yr.ends_on or (
        effective_to is not None and effective_to > yr.ends_on + timedelta(days=1)
    ):
        raise InvalidInput("Working pattern effective dates must fit within the academic year boundaries.")


def _end_operational_record(row: Any, local_today: date, effective_to: date | None) -> None:
    """Retire without rewriting history: never-effective records are CANCELLED; effective ones are
    end-dated (not before today) and keep their past period (F-12)."""
    if effective_to is not None and effective_to < local_today:
        raise InvalidInput("effective_to cannot be in the past; past applicability is preserved.")
    # One that starts today is already in effect: it is voided by retiring it outright, but a
    # later end date asked for is honoured.
    starts_today_and_runs_on = (
        row.effective_from == local_today and effective_to is not None and effective_to > local_today
    )
    if row.status == DRAFT or (row.effective_from >= local_today and not starts_today_and_runs_on):
        row.status = CANCELLED
        return
    end = effective_to if effective_to is not None else local_today
    if end <= row.effective_from:
        raise InvalidInput("effective_to must be after effective_from.")
    if row.effective_to is None or row.effective_to > end:
        row.effective_to = end
    row.status = RETIRED


def _require_historical_authority(session: Session, ctx: AuthContext, school_id: int) -> None:
    """Recording or correcting the past is a School-administrator act, on top of the ordinary
    configuration permission. It is never implied by the permission to configure the future."""
    resolve(session, ctx).require("school.administer", school_id)


def _clean_historical_reason(reason: str | None) -> str:
    clean = (reason or "").strip()
    if not clean or len(clean) > 500:
        raise InvalidInput("A historical record needs a reason of 1 to 500 characters.")
    return clean


def _check_historical_window(
    session: Session,
    organization_id: int,
    school: School,
    model: Any,
    effective_to: date | None,
) -> None:
    """A historical record must end before anything the School has actually been operating on.

    It ends no later than today (School-local) and no later than the first prospective record of
    its kind ever made, so it can only fill dates that were resolved from defaults. It therefore
    never changes a date an operational record already governed.
    """
    if effective_to is None:
        raise InvalidInput("A historical record needs an effective_to date.")
    today = _local_today(session, organization_id, school)
    first_operational = session.scalar(
        select(func.min(model.effective_from)).where(
            model.organization_id == organization_id,
            model.school_id == school.id,
            model.status.in_(OPERATIONAL_HISTORY),
            model.is_historical.is_(False),
        )
    )
    ceiling = today if first_operational is None else min(today, first_operational)
    if effective_to > ceiling:
        raise Conflict(
            "A historical record must end before the School's operating history begins "
            f"(on or before {ceiling.isoformat()}); it cannot change dates already governed."
        )


def _void_historical(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    model: Any,
    row_id: int,
    *,
    kind: str,
    expected_row_version: int,
    change_reason: str,
) -> Any:
    """Correct a recorded history: withdraw the record (kept, flagged CANCELLED) so a corrected one
    can be recorded in its place. Only historical records, only by a School administrator."""
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    _acc = resolve(session, ctx)
    _acc.require("academic_calendar.manage" if kind == "working_pattern" else "academic.manage", school_id)
    _require_historical_authority(session, ctx, school_id)
    _require_school(session, organization_id, school_id, require_active=True)
    reason = _clean_historical_reason(change_reason)
    row = session.scalar(
        select(model)
        .where(model.organization_id == organization_id, model.school_id == school_id, model.id == row_id)
        .with_for_update()
    )
    if row is None:
        raise NotFound("Record not found.")
    if kind == "working_pattern" and getattr(row, "academic_year_id", None) is not None:
        _acc.require_resource("academic_calendar.manage", school_id, "ACADEMIC_YEAR", row.academic_year_id)  # R2
    if row.row_version != expected_row_version:
        raise Conflict("Record was modified concurrently.")
    if not row.is_historical:
        raise Conflict("Only a historical record can be corrected this way; retire an operational record instead.")
    if row.status not in (DRAFT, RETIRED):
        raise Conflict("This historical record has already been withdrawn.")
    before = {
        "status": row.status,
        "effective_from": row.effective_from.isoformat(),
        "effective_to": row.effective_to.isoformat() if row.effective_to else None,
        "recorded_reason": row.historical_reason,
    }
    row.status = CANCELLED
    row.row_version += 1
    session.flush()
    tenant_event(
        session,
        ctx,
        f"school_{kind}.historical_voided",
        row,
        changes={"before": before, "correction_reason": reason},
    )
    return row


def _retire_operational(row: Any, local_today: date, effective_to: date | None, label: str) -> None:
    """Retire an operational record, or bring forward the end of one already scheduled to end.

    A record retired with a future end date still governs the days until then; it may be ended
    sooner (never later, and never before today), so a scheduled retirement can be advanced
    without rewriting any past day. Recorded history is corrected, not retired.
    """
    if row.is_historical:
        raise Conflict(f"{label} is recorded history; correct it with the historical correction operation.")
    if row.status in (DRAFT, ACTIVE):
        _end_operational_record(row, local_today, effective_to)
        return
    if row.status == RETIRED and row.effective_to is not None and row.effective_to > local_today:
        if effective_to is None or effective_to >= row.effective_to:
            raise InvalidInput("effective_to must be earlier than the scheduled end to bring it forward.")
        _end_operational_record(row, local_today, effective_to)
        return
    raise Conflict(f"{label} is already retired.")


def list_working_patterns(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int
) -> list[SchoolWorkingPattern]:
    _enforce_school_ctx(ctx, school_id)
    _acc = resolve(session, ctx)
    _acc.require("academic.view", school_id)
    _require_school(session, organization_id, school_id, require_active=False)
    _hidden = _acc.resource_denied_ids("academic.view", "ACADEMIC_YEAR", school_id)  # R2
    return [
        p
        for p in session.scalars(
            select(SchoolWorkingPattern)
            .where(
                SchoolWorkingPattern.organization_id == organization_id,
                SchoolWorkingPattern.school_id == school_id,
            )
            .order_by(SchoolWorkingPattern.effective_from.desc(), SchoolWorkingPattern.id.desc())
        ).all()
        if p.academic_year_id not in _hidden
    ]


def create_working_pattern(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    *,
    pattern_code: str,
    name: str,
    pattern_type: str,
    weekdays: list[str],
    anchor_date: date | None = None,
    alternate_weekdays: list[str] | None = None,
    week_of_month_rules: dict[str, list[int]] | None = None,
    campus_id: int | None = None,
    academic_year_id: int | None = None,
    effective_from: date,
    effective_to: date | None = None,
    historical: bool = False,
    historical_reason: str | None = None,
) -> SchoolWorkingPattern:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    _acc = resolve(session, ctx)
    _acc.require("academic_calendar.manage", school_id)
    if academic_year_id is not None:
        _acc.require_resource("academic_calendar.manage", school_id, "ACADEMIC_YEAR", academic_year_id)  # R2
    school = _require_school(session, organization_id, school_id, require_active=True)
    clean_historical_reason = None
    if historical:
        _require_historical_authority(session, ctx, school_id)
        clean_historical_reason = _clean_historical_reason(historical_reason)
    elif historical_reason is not None:
        raise InvalidInput("historical_reason applies only to a historical record.")

    code = _clean_code(pattern_code, "pattern_code")
    clean_name = name.strip()
    if not clean_name:
        raise InvalidInput("name is required.")
    if effective_to is not None and effective_to <= effective_from:
        raise InvalidInput("effective_to must be after effective_from.")

    p_type = pattern_type.strip().upper()
    if p_type not in WORKING_PATTERN_TYPES:
        raise InvalidInput("Invalid pattern_type.")
    clean_days, clean_alt, clean_wom = _validate_pattern_rules(
        p_type, weekdays, anchor_date, alternate_weekdays, week_of_month_rules
    )

    if historical:
        _check_historical_window(session, organization_id, school, SchoolWorkingPattern, effective_to)
    if campus_id is not None:
        _validate_campus_for_school(session, organization_id, school_id, campus_id, effective_from, effective_to)
    _validate_pattern_year(
        session, organization_id, school_id, academic_year_id, effective_from, effective_to, historical=historical
    )

    # F-32: a code is reusable as the next revision once every earlier revision is retired or
    # cancelled, so a pattern can be corrected without inventing a new code.
    prior = session.scalars(
        select(SchoolWorkingPattern)
        .where(
            SchoolWorkingPattern.organization_id == organization_id,
            SchoolWorkingPattern.school_id == school_id,
            SchoolWorkingPattern.pattern_code == code,
        )
        .with_for_update()
    ).all()
    if any(p.status in (DRAFT, ACTIVE) for p in prior):
        raise Conflict("pattern_code already exists in this School.")
    revision = max((p.revision_number for p in prior), default=0) + 1

    row = SchoolWorkingPattern(
        organization_id=organization_id,
        school_id=school_id,
        campus_id=campus_id,
        academic_year_id=academic_year_id,
        pattern_code=code,
        revision_number=revision,
        name=clean_name,
        pattern_type=p_type,
        weekdays_json=clean_days,
        anchor_date=anchor_date,
        alternate_weekdays_json=clean_alt,
        week_of_month_rules_json=clean_wom,
        effective_from=effective_from,
        effective_to=effective_to,
        status=DRAFT,
        is_historical=historical,
        historical_reason=clean_historical_reason,
    )
    session.add(row)
    session.flush()
    tenant_event(
        session,
        ctx,
        "school_working_pattern.created",
        row,
        changes={
            "pattern_code": code,
            "pattern_type": p_type,
            "is_historical": historical,
            "historical_reason": clean_historical_reason,
        },
    )
    return row


def activate_working_pattern(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    pattern_id: int,
    *,
    expected_row_version: int,
) -> SchoolWorkingPattern:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    _acc = resolve(session, ctx)
    _acc.require("academic_calendar.manage", school_id)
    _require_school(session, organization_id, school_id, require_active=True)

    row = session.scalar(
        select(SchoolWorkingPattern)
        .where(
            SchoolWorkingPattern.organization_id == organization_id,
            SchoolWorkingPattern.school_id == school_id,
            SchoolWorkingPattern.id == pattern_id,
        )
        .with_for_update()
    )
    if row is None:
        raise NotFound("Working pattern not found.")
    if row.academic_year_id is not None:
        _acc.require_resource("academic_calendar.manage", school_id, "ACADEMIC_YEAR", row.academic_year_id)  # R2
    if row.row_version != expected_row_version:
        raise Conflict("Working pattern was modified concurrently.")
    if row.status != DRAFT:
        raise Conflict("Only DRAFT working patterns can be activated.")
    school = _require_school(session, organization_id, school_id)
    if row.is_historical:
        _require_historical_authority(session, ctx, school_id)
        _check_historical_window(session, organization_id, school, SchoolWorkingPattern, row.effective_to)
    # F-13: the year and campus may have changed since the draft was written.
    _validate_pattern_year(
        session, organization_id, school_id, row.academic_year_id, row.effective_from, row.effective_to,
        historical=row.is_historical,
    )
    if row.campus_id is not None:
        _validate_campus_for_school(
            session, organization_id, school_id, row.campus_id, row.effective_from, row.effective_to,
            written_at=row.created_at,
        )
    # F-13: past days already resolved through broader scopes or setting defaults; a prospective
    # pattern starting in the past would silently change them. Recorded history (checked above)
    # is the one way to describe the past, and it cannot reach a date an operational record governed.
    if not row.is_historical and row.effective_from < _local_today(session, organization_id, school):
        raise Conflict("A working pattern cannot take effect in the past; update its effective_from.")

    # History-aware overlap: a backdated pattern may not override days another pattern governed.
    peers = list(
        session.scalars(
            select(SchoolWorkingPattern)
            .where(
                SchoolWorkingPattern.organization_id == organization_id,
                SchoolWorkingPattern.school_id == school_id,
                SchoolWorkingPattern.status.in_(OPERATIONAL_HISTORY),
                SchoolWorkingPattern.id != row.id,
            )
            .with_for_update()
        ).all()
    )
    assignments = _campus_assignments(session, organization_id, school_id) if row.campus_id is not None else []
    own = campus_record_assignment(row, assignments)
    for peer in peers:
        if (
            peer.campus_id == row.campus_id
            # Patterns of different assignment periods can never both apply (L-6).
            and (row.campus_id is None or campus_record_assignment(peer, assignments) is own)
            and peer.academic_year_id == row.academic_year_id
            and _intervals_overlap(row.effective_from, row.effective_to, peer.effective_from, peer.effective_to)
        ):
            raise Conflict("An overlapping ACTIVE or historically effective working pattern exists at this scope level.")

    # Recorded history has ended, so it is never ACTIVE: it is RETIRED on arrival and still
    # resolves its past dates.
    row.status = RETIRED if row.is_historical else ACTIVE
    row.row_version += 1
    session.flush()
    tenant_event(
        session,
        ctx,
        "school_working_pattern.historical_recorded" if row.is_historical else "school_working_pattern.activated",
        row,
        changes={"status": row.status, "is_historical": row.is_historical},
    )
    return row


def update_working_pattern(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    pattern_id: int,
    *,
    name: str | None = None,
    pattern_type: str | None = None,
    weekdays: list[str] | None = None,
    anchor_date: date | None = None,
    alternate_weekdays: list[str] | None = None,
    week_of_month_rules: dict[str, list[int]] | None = None,
    campus_id: int | None = None,
    academic_year_id: int | None = None,
    effective_from: date | None = None,
    effective_to: date | None = None,
    clear_effective_to: bool = False,
    clear_campus: bool = False,
    clear_academic_year: bool = False,
    expected_row_version: int,
) -> SchoolWorkingPattern:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    _acc = resolve(session, ctx)
    _acc.require("academic_calendar.manage", school_id)
    if academic_year_id is not None:
        _acc.require_resource("academic_calendar.manage", school_id, "ACADEMIC_YEAR", academic_year_id)  # R2
    school = _require_school(session, organization_id, school_id, require_active=True)
    if (clear_effective_to and effective_to is not None) or (clear_campus and campus_id is not None) or (
        clear_academic_year and academic_year_id is not None
    ):
        raise InvalidInput("A field cannot be both set and cleared.")

    row = session.scalar(
        select(SchoolWorkingPattern)
        .where(
            SchoolWorkingPattern.organization_id == organization_id,
            SchoolWorkingPattern.school_id == school_id,
            SchoolWorkingPattern.id == pattern_id,
        )
        .with_for_update()
    )
    if row is None:
        raise NotFound("Working pattern not found.")
    if row.academic_year_id is not None:
        _acc.require_resource("academic_calendar.manage", school_id, "ACADEMIC_YEAR", row.academic_year_id)  # R2
    if row.row_version != expected_row_version:
        raise Conflict("Working pattern was modified concurrently.")
    if row.status != DRAFT:
        raise Conflict("Only DRAFT working patterns can be updated.")
    if row.is_historical:
        _require_historical_authority(session, ctx, school_id)
        if clear_effective_to:
            raise InvalidInput("A historical record must keep its effective_to date.")

    eff_from = effective_from if effective_from is not None else row.effective_from
    eff_to = None if clear_effective_to else (effective_to if effective_to is not None else row.effective_to)
    if eff_to is not None and eff_to <= eff_from:
        raise InvalidInput("effective_to must be after effective_from.")
    if row.is_historical:
        _check_historical_window(session, organization_id, school, SchoolWorkingPattern, eff_to)

    new_campus_id = None if clear_campus else (campus_id if campus_id is not None else row.campus_id)
    if new_campus_id is not None:
        _validate_campus_for_school(
            session, organization_id, school_id, new_campus_id, eff_from, eff_to, written_at=row.created_at
        )

    new_year_id = None if clear_academic_year else (academic_year_id if academic_year_id is not None else row.academic_year_id)
    _validate_pattern_year(
        session, organization_id, school_id, new_year_id, eff_from, eff_to, historical=row.is_historical
    )

    new_type = row.pattern_type
    if pattern_type is not None:
        new_type = pattern_type.strip().upper()
        if new_type not in WORKING_PATTERN_TYPES:
            raise InvalidInput("Invalid pattern_type.")

    new_days = row.weekdays_json if weekdays is None else weekdays
    new_anchor = row.anchor_date if anchor_date is None else anchor_date
    new_alt = row.alternate_weekdays_json if alternate_weekdays is None else alternate_weekdays
    new_wom = row.week_of_month_rules_json if week_of_month_rules is None else week_of_month_rules
    clean_days, clean_alt, clean_wom = _validate_pattern_rules(
        new_type, new_days, new_anchor, new_alt, new_wom
    )

    if name is not None:
        clean_name = name.strip()
        if not clean_name:
            raise InvalidInput("name cannot be blank.")
        row.name = clean_name
    row.pattern_type = new_type
    row.weekdays_json = clean_days
    row.anchor_date = new_anchor
    row.alternate_weekdays_json = clean_alt
    row.week_of_month_rules_json = clean_wom
    row.campus_id = new_campus_id
    row.academic_year_id = new_year_id
    row.effective_from = eff_from
    row.effective_to = eff_to
    row.row_version += 1
    session.flush()
    tenant_event(session, ctx, "school_working_pattern.updated", row, changes={"pattern_type": new_type})
    return row


def retire_working_pattern(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    pattern_id: int,
    *,
    effective_to: date | None = None,
    expected_row_version: int,
) -> SchoolWorkingPattern:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    _acc = resolve(session, ctx)
    _acc.require("academic_calendar.manage", school_id)
    _require_school(session, organization_id, school_id, require_active=True)

    row = session.scalar(
        select(SchoolWorkingPattern)
        .where(
            SchoolWorkingPattern.organization_id == organization_id,
            SchoolWorkingPattern.school_id == school_id,
            SchoolWorkingPattern.id == pattern_id,
        )
        .with_for_update()
    )
    if row is None:
        raise NotFound("Working pattern not found.")
    if row.academic_year_id is not None:
        _acc.require_resource("academic_calendar.manage", school_id, "ACADEMIC_YEAR", row.academic_year_id)  # R2
    if row.row_version != expected_row_version:
        raise Conflict("Working pattern was modified concurrently.")
    school = _require_school(session, organization_id, school_id)
    _retire_operational(row, _local_today(session, organization_id, school), effective_to, "Working pattern")
    row.row_version += 1
    session.flush()
    tenant_event(
        session, ctx, "school_working_pattern.retired", row, changes={"status": row.status, "effective_to": row.effective_to}
    )
    return row


def list_school_shifts(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int
) -> list[SchoolShift]:
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("academic.view", school_id)
    _require_school(session, organization_id, school_id, require_active=False)
    return list(
        session.scalars(
            select(SchoolShift)
            .where(SchoolShift.organization_id == organization_id, SchoolShift.school_id == school_id)
            .order_by(SchoolShift.start_time_local, SchoolShift.id)
        ).all()
    )


def create_school_shift(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    *,
    shift_code: str,
    name: str,
    start_time_local: str,
    end_time_local: str,
    campus_id: int | None = None,
    effective_from: date,
    effective_to: date | None = None,
    historical: bool = False,
    historical_reason: str | None = None,
) -> SchoolShift:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("academic.manage", school_id)
    school = _require_school(session, organization_id, school_id, require_active=True)
    clean_historical_reason = None
    if historical:
        _require_historical_authority(session, ctx, school_id)
        clean_historical_reason = _clean_historical_reason(historical_reason)
    elif historical_reason is not None:
        raise InvalidInput("historical_reason applies only to a historical record.")

    code = _clean_code(shift_code, "shift_code")
    clean_name = name.strip()
    if not clean_name:
        raise InvalidInput("name is required.")
    start_t = _validate_hhmm(start_time_local, "start_time_local")
    end_t = _validate_hhmm(end_time_local, "end_time_local")
    if end_t <= start_t:
        raise InvalidInput("end_time_local must be after start_time_local (overnight shifts are not supported).")
    if effective_to is not None and effective_to <= effective_from:
        raise InvalidInput("effective_to must be after effective_from.")
    if historical:
        _check_historical_window(session, organization_id, school, SchoolShift, effective_to)
    if campus_id is not None:
        _validate_campus_for_school(session, organization_id, school_id, campus_id, effective_from, effective_to)

    prior = session.scalars(
        select(SchoolShift)
        .where(
            SchoolShift.organization_id == organization_id,
            SchoolShift.school_id == school_id,
            SchoolShift.shift_code == code,
        )
        .with_for_update()
    ).all()
    if any(p.status in (DRAFT, ACTIVE) for p in prior):
        raise Conflict("shift_code already exists in this School.")
    revision = max((p.revision_number for p in prior), default=0) + 1

    row = SchoolShift(
        organization_id=organization_id,
        school_id=school_id,
        campus_id=campus_id,
        shift_code=code,
        revision_number=revision,
        name=clean_name,
        start_time_local=start_t,
        end_time_local=end_t,
        effective_from=effective_from,
        effective_to=effective_to,
        status=DRAFT,
        is_historical=historical,
        historical_reason=clean_historical_reason,
    )
    session.add(row)
    session.flush()
    tenant_event(
        session,
        ctx,
        "school_shift.created",
        row,
        changes={
            "shift_code": code,
            "start_time_local": start_t,
            "end_time_local": end_t,
            "is_historical": historical,
            "historical_reason": clean_historical_reason,
        },
    )
    return row


def activate_school_shift(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    shift_id: int,
    *,
    expected_row_version: int,
) -> SchoolShift:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("academic.manage", school_id)
    _require_school(session, organization_id, school_id, require_active=True)

    row = session.scalar(
        select(SchoolShift)
        .where(
            SchoolShift.organization_id == organization_id,
            SchoolShift.school_id == school_id,
            SchoolShift.id == shift_id,
        )
        .with_for_update()
    )
    if row is None:
        raise NotFound("School shift not found.")
    if row.row_version != expected_row_version:
        raise Conflict("School shift was modified concurrently.")
    if row.status != DRAFT:
        raise Conflict("Only DRAFT shifts can be activated.")
    school = _require_school(session, organization_id, school_id)
    if row.is_historical:
        _require_historical_authority(session, ctx, school_id)
        _check_historical_window(session, organization_id, school, SchoolShift, row.effective_to)
    if row.campus_id is not None:
        _validate_campus_for_school(
            session, organization_id, school_id, row.campus_id, row.effective_from, row.effective_to,
            written_at=row.created_at,
        )
    local_today = _local_today(session, organization_id, school)
    if not row.is_historical and row.effective_from < local_today:
        # F-13: past days already resolved through other shifts or the default operating hours.
        raise Conflict("A shift cannot take effect in the past; update its effective_from.")

    revisions = session.scalars(
        select(SchoolShift)
        .where(
            SchoolShift.organization_id == organization_id,
            SchoolShift.school_id == school_id,
            SchoolShift.shift_code == row.shift_code,
            SchoolShift.status.in_(OPERATIONAL_HISTORY),
            SchoolShift.id != row.id,
        )
        .with_for_update()
    ).all()
    assignments = _campus_assignments(session, organization_id, school_id) if row.campus_id is not None else []
    own = campus_record_assignment(row, assignments)
    for peer in revisions:
        same_place = None in (peer.campus_id, row.campus_id) or (
            peer.campus_id == row.campus_id
            # Revisions of different assignment periods can never both apply (L-6).
            and campus_record_assignment(peer, assignments) is own
        )
        if same_place and _intervals_overlap(
            row.effective_from, row.effective_to, peer.effective_from, peer.effective_to
        ):
            raise Conflict("An earlier revision of this shift still applies on those dates.")

    row.status = RETIRED if row.is_historical else ACTIVE
    row.row_version += 1
    session.flush()
    tenant_event(
        session,
        ctx,
        "school_shift.historical_recorded" if row.is_historical else "school_shift.activated",
        row,
        changes={"status": row.status, "is_historical": row.is_historical},
    )
    return row


def update_school_shift(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    shift_id: int,
    *,
    name: str | None = None,
    start_time_local: str | None = None,
    end_time_local: str | None = None,
    campus_id: int | None = None,
    effective_from: date | None = None,
    effective_to: date | None = None,
    clear_effective_to: bool = False,
    clear_campus: bool = False,
    expected_row_version: int,
) -> SchoolShift:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("academic.manage", school_id)
    school = _require_school(session, organization_id, school_id, require_active=True)
    if (clear_effective_to and effective_to is not None) or (clear_campus and campus_id is not None):
        raise InvalidInput("A field cannot be both set and cleared.")

    row = session.scalar(
        select(SchoolShift)
        .where(
            SchoolShift.organization_id == organization_id,
            SchoolShift.school_id == school_id,
            SchoolShift.id == shift_id,
        )
        .with_for_update()
    )
    if row is None:
        raise NotFound("School shift not found.")
    if row.row_version != expected_row_version:
        raise Conflict("School shift was modified concurrently.")
    if row.status != DRAFT:
        raise Conflict("Only DRAFT shifts can be updated.")
    if row.is_historical:
        _require_historical_authority(session, ctx, school_id)
        if clear_effective_to:
            raise InvalidInput("A historical record must keep its effective_to date.")

    start_t = _validate_hhmm(start_time_local, "start_time_local") if start_time_local is not None else row.start_time_local
    end_t = _validate_hhmm(end_time_local, "end_time_local") if end_time_local is not None else row.end_time_local
    if end_t <= start_t:
        raise InvalidInput("end_time_local must be after start_time_local.")

    eff_from = effective_from if effective_from is not None else row.effective_from
    eff_to = None if clear_effective_to else (effective_to if effective_to is not None else row.effective_to)
    if eff_to is not None and eff_to <= eff_from:
        raise InvalidInput("effective_to must be after effective_from.")
    if row.is_historical:
        _check_historical_window(session, organization_id, school, SchoolShift, eff_to)

    new_campus_id = None if clear_campus else (campus_id if campus_id is not None else row.campus_id)
    if new_campus_id is not None:
        _validate_campus_for_school(
            session, organization_id, school_id, new_campus_id, eff_from, eff_to, written_at=row.created_at
        )

    if name is not None:
        clean_name = name.strip()
        if not clean_name:
            raise InvalidInput("name cannot be blank.")
        row.name = clean_name
    row.start_time_local = start_t
    row.end_time_local = end_t
    row.campus_id = new_campus_id
    row.effective_from = eff_from
    row.effective_to = eff_to
    row.row_version += 1
    session.flush()
    tenant_event(
        session,
        ctx,
        "school_shift.updated",
        row,
        changes={"start_time_local": start_t, "end_time_local": end_t},
    )
    return row


def retire_school_shift(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    shift_id: int,
    *,
    effective_to: date | None = None,
    expected_row_version: int,
) -> SchoolShift:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("academic.manage", school_id)
    _require_school(session, organization_id, school_id, require_active=True)

    row = session.scalar(
        select(SchoolShift)
        .where(
            SchoolShift.organization_id == organization_id,
            SchoolShift.school_id == school_id,
            SchoolShift.id == shift_id,
        )
        .with_for_update()
    )
    if row is None:
        raise NotFound("School shift not found.")
    if row.row_version != expected_row_version:
        raise Conflict("School shift was modified concurrently.")
    school = _require_school(session, organization_id, school_id)
    _retire_operational(row, _local_today(session, organization_id, school), effective_to, "School shift")
    row.row_version += 1
    session.flush()
    tenant_event(session, ctx, "school_shift.retired", row, changes={"status": row.status, "effective_to": row.effective_to})
    return row


def _evaluate_pattern_for_date(pattern: SchoolWorkingPattern, target_date: date) -> bool:
    wd_code = VALID_WEEKDAYS[target_date.weekday()]
    if pattern.pattern_type == "WEEKLY":
        return wd_code in (pattern.weekdays_json or [])
    if pattern.pattern_type == "ALTERNATING_WEEKS":
        assert pattern.anchor_date is not None
        week_idx = (target_date - pattern.anchor_date).days // 7
        active_days = pattern.weekdays_json if (week_idx % 2 == 0) else (pattern.alternate_weekdays_json or [])
        return wd_code in (active_days or [])
    if pattern.pattern_type == "WEEK_OF_MONTH":
        rules = pattern.week_of_month_rules_json or {}
        if wd_code in rules:
            nth = ((target_date.day - 1) // 7) + 1
            return nth in rules[wd_code]
        return wd_code in (pattern.weekdays_json or [])
    return False


def _effective_operational_defaults(
    session: Session, organization_id: int, school_id: int, target_date: date
) -> tuple[list[str], str, str]:
    """F-30: the operating defaults come from the one authoritative setting resolver, so a Trust
    setting with allow_school_override=False wins over a School value, and past dates use the
    settings effective then (F-12)."""
    from app.policies.service import _resolve_setting_for_date

    values = {
        key: _resolve_setting_for_date(session, organization_id, school_id, key, target_date)["value"]
        for key in ("working_days", "day_start_time", "day_end_time")
    }
    return list(values["working_days"]), str(values["day_start_time"]), str(values["day_end_time"])


def resolve_working_day_and_shifts(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    target_date: date,
    *,
    campus_id: int | None = None,
    academic_year_id: int | None = None,
) -> dict[str, Any]:
    """Deterministic working-day & operating-window resolution (SCH-027)."""
    _enforce_school_ctx(ctx, school_id)
    _acc = resolve(session, ctx)
    _acc.require("academic.view", school_id)
    school = _require_school(session, organization_id, school_id, require_active=False)
    org = session.get(Organization, organization_id)
    tz_name = school.timezone or (org.timezone if org is not None else "Asia/Kolkata")
    # Validate zoneinfo resolution
    ZoneInfo(tz_name)

    if academic_year_id is not None:
        yr = session.scalar(
            select(AcademicYear).where(
                AcademicYear.organization_id == organization_id,
                AcademicYear.school_id == school_id,
                AcademicYear.id == academic_year_id,
            )
        )
        if yr is None:
            raise NotFound("Academic year not found in this School.")
        if target_date < yr.starts_on or target_date > yr.ends_on:
            raise InvalidInput("target_date is outside the specified academic year.")
    else:
        # D-02: closing or archiving a year must not change what a past date resolves to. A year
        # archived straight from DRAFT never took effect (it has no activated_at).
        candidates = session.scalars(
            select(AcademicYear).where(
                AcademicYear.organization_id == organization_id,
                AcademicYear.school_id == school_id,
                AcademicYear.status.in_((ACTIVE, CLOSED, ARCHIVED)),
                AcademicYear.activated_at.is_not(None),
                AcademicYear.starts_on <= target_date,
                AcademicYear.ends_on >= target_date,
            )
        ).all()
        rank = {ACTIVE: 0, CLOSED: 1, ARCHIVED: 2}
        yr = min(candidates, key=lambda y: (rank[y.status], -y.activated_at.timestamp(), -y.id), default=None)
        if yr is not None:
            academic_year_id = yr.id

    if academic_year_id is not None:
        _acc.require_resource("academic.view", school_id, "ACADEMIC_YEAR", academic_year_id)  # R2
    if campus_id is not None:
        campus_assignments = list(
            session.scalars(
                select(SchoolCampusAssignment).where(
                    SchoolCampusAssignment.organization_id == organization_id,
                    SchoolCampusAssignment.school_id == school_id,
                    SchoolCampusAssignment.campus_id == campus_id,
                )
            ).all()
        )
        if not campus_assignments:
            raise NotFound("Campus is not assigned to this School.")
        if not any(
            a.status == ORG_ACTIVE
            and a.starts_on <= target_date
            and (a.ends_on is None or target_date < a.ends_on)
            for a in campus_assignments
        ):
            raise Conflict("Campus is not actively assigned to this School on target_date.")

    # Active shifts applicable on target_date
    shifts = list(
        session.scalars(
            select(SchoolShift).where(
                SchoolShift.organization_id == organization_id,
                SchoolShift.school_id == school_id,
                SchoolShift.status.in_(OPERATIONAL_HISTORY),
                SchoolShift.effective_from <= target_date,
                (SchoolShift.effective_to.is_(None)) | (SchoolShift.effective_to > target_date),
            )
        ).all()
    )
    assignments = _campus_assignments(session, organization_id, school_id) if campus_id is not None else []
    applicable_shifts = [
        s for s in shifts
        if s.campus_id is None or (s.campus_id == campus_id and applies_at_campus(s, assignments, target_date))
    ]

    default_days, default_start, default_end = _effective_operational_defaults(
        session, organization_id, school_id, target_date
    )

    def _result(
        is_working: bool,
        source: str,
        *,
        pattern_id: int | None = None,
        entry_id: int | None = None,
        historical: bool = False,
    ) -> dict[str, Any]:
        windows = (
            [
                {
                    "shift_id": s.id,
                    "shift_code": s.shift_code,
                    "name": s.name,
                    "campus_id": s.campus_id,
                    "start_time_local": s.start_time_local,
                    "end_time_local": s.end_time_local,
                }
                for s in applicable_shifts
            ]
            if is_working
            else []
        )
        if is_working and not windows:
            windows = [
                {
                    "shift_id": None,
                    "shift_code": "SCHOOL_DEFAULT",
                    "name": "School Default Operating Hours",
                    "campus_id": campus_id,
                    "start_time_local": default_start,
                    "end_time_local": default_end,
                }
            ]
        return {
            "target_date": target_date,
            "timezone": tz_name,
            "is_working_day": is_working,
            "resolution_source": source,
            "working_pattern_id": pattern_id,
            "calendar_entry_id": entry_id,
            "from_historical_record": historical,
            "operating_windows": windows,
        }

    # 1. Date-specific calendar exception
    entries = list(
        session.scalars(
            select(AcademicCalendarEntry)
            .where(
                AcademicCalendarEntry.organization_id == organization_id,
                AcademicCalendarEntry.school_id == school_id,
                AcademicCalendarEntry.status == ACTIVE,
                AcademicCalendarEntry.starts_on <= target_date,
                AcademicCalendarEntry.ends_on >= target_date,
                # A year that has not taken effect (still DRAFT, or archived straight from DRAFT, D-02)
                # decides nothing: a School can prepare next year's calendar without touching the
                # days now governed. Asking for that year by name previews it.
                AcademicCalendarEntry.academic_year_id.in_(
                    select(AcademicYear.id).where(
                        AcademicYear.organization_id == organization_id,
                        AcademicYear.school_id == school_id,
                        AcademicYear.activated_at.is_not(None) | (AcademicYear.id == academic_year_id),
                    )
                ),
            )
            .order_by(AcademicCalendarEntry.id.desc())
        ).all()
    )
    explicit_flags = {bool(ent.is_working_day) for ent in entries if ent.is_working_day is not None}
    if len(explicit_flags) > 1:
        raise Conflict("Contradictory calendar working-day exceptions exist for this date.")
    for ent in entries:
        if ent.is_working_day is not None:
            return _result(bool(ent.is_working_day), "CALENDAR_EXCEPTION", entry_id=ent.id)
    for ent in entries:
        if ent.entry_type in ("HOLIDAY", "VACATION"):
            return _result(False, "CALENDAR_HOLIDAY", entry_id=ent.id)

    # 2. Effective-dated working pattern (Campus+Year > Campus > Year > School)
    patterns = list(
        session.scalars(
            select(SchoolWorkingPattern).where(
                SchoolWorkingPattern.organization_id == organization_id,
                SchoolWorkingPattern.school_id == school_id,
                SchoolWorkingPattern.status.in_(OPERATIONAL_HISTORY),
                SchoolWorkingPattern.effective_from <= target_date,
                (SchoolWorkingPattern.effective_to.is_(None)) | (SchoolWorkingPattern.effective_to > target_date),
            )
        ).all()
    )
    eligible = [
        p
        for p in patterns
        if (p.campus_id is None or (p.campus_id == campus_id and applies_at_campus(p, assignments, target_date)))
        and (p.academic_year_id is None or (academic_year_id is not None and p.academic_year_id == academic_year_id))
    ]
    if eligible:
        eligible.sort(
            key=lambda p: (
                p.campus_id is not None,
                p.academic_year_id is not None,
                p.effective_from,
                p.id,
            ),
            reverse=True,
        )
        chosen = eligible[0]
        return _result(
            _evaluate_pattern_for_date(chosen, target_date),
            "WORKING_PATTERN",
            pattern_id=chosen.id,
            historical=chosen.is_historical,
        )

    # 3. School working_days default setting fallback
    wd_code = VALID_WEEKDAYS[target_date.weekday()]
    return _result(wd_code in default_days, "SCHOOL_SETTING_DEFAULT")


def void_historical_working_pattern(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    pattern_id: int,
    *,
    expected_row_version: int,
    change_reason: str,
) -> SchoolWorkingPattern:
    return _void_historical(
        session, ctx, organization_id, school_id, SchoolWorkingPattern, pattern_id,
        kind="working_pattern", expected_row_version=expected_row_version, change_reason=change_reason,
    )


def void_historical_school_shift(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    shift_id: int,
    *,
    expected_row_version: int,
    change_reason: str,
) -> SchoolShift:
    return _void_historical(
        session, ctx, organization_id, school_id, SchoolShift, shift_id,
        kind="shift", expected_row_version=expected_row_version, change_reason=change_reason,
    )
