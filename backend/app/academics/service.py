"""Academic foundation service: boards, templates, configs, years, calendars, and hierarchy."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from typing import Any, TypeVar

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.audit.events import _plain, tenant_event
from app.authz.access import Access, lock_organization, resolve
from app.authz.context import AuthContext
from app.db.columns import UTC_NOW
from app.teaching.models import StaffTeachingAssignment
from contextlib import nullcontext

from app.db.transaction import service_transaction
from app.academics.curriculum_lineage import (
    lineage_problems,
    require_consistent,
    require_no_new_problems,
)
from app.errors import AccessDenied, ConcurrentUpdate, Conflict, InvalidInput, NotFound
from app.academics.models import (
    ACADEMIC_YEAR_STATUSES,
    ACTIVE,
    ARCHIVED,
    CALENDAR_ENTRY_STATUSES,
    CALENDAR_ENTRY_TYPES,
    CLOSED,
    CONFIG_STATUSES,
    DRAFT,
    INACTIVE,
    PROGRESSION_OUTCOMES,
    PROGRESSION_STATUSES,
    UNIT_STATUSES,
    AcademicBoard,
    AcademicCalendarEntry,
    AcademicClass,
    AcademicDepartment,
    AcademicLevel,
    AcademicProgressionRule,
    AcademicSection,
    AcademicStream,
    AcademicTemplate,
    AcademicTemplateVersion,
    AcademicTerm,
    AcademicYear,
    SchoolAcademicConfig,
)
from app.organizations._guards import require_active_tenant_user
from app.organizations.models import Organization, School
from app.validation import code_value, date_value, text_value

_UNCHANGED: Any = object()
_T = TypeVar("_T")


def _diff_changes(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    return {k: {'from': _plain(v), 'to': _plain(after[k])} for k, v in before.items() if v != after[k]}


def _context(
    session: Session,
    user_id: int,
    organization_id: int,
    action: str,
    correlation_id: str | None,
) -> AuthContext:
    return require_active_tenant_user(
        session,
        user_id,
        organization_id,
        action_code=action,
        platform_message="Platform operators use a support grant, not school academic administration.",
        correlation_id=correlation_id,
    )


def _joined_or_owned_transaction(session: Session, joined: bool):
    """The ``*_for_user`` creators own their transaction, unless a caller that already
    holds an authorized context and an open transaction (bulk import, F-28/F-50) joins
    them, so ordinary and bulk creation share one set of invariants."""
    return nullcontext() if joined else service_transaction(session)


def _require_school(
    session: Session,
    context: AuthContext,
    school_id: int,
    permission: str,
    *,
    lock_school: bool = False,
    require_active_school: bool | None = None,
) -> tuple[Organization, School, Access]:
    org = lock_organization(session, context.organization_id, exclusive=False)
    if org is None:
        raise AccessDenied("Not permitted.")
    query = select(School).where(
        School.organization_id == context.organization_id,
        School.id == school_id,
    )
    if lock_school:
        query = query.with_for_update()
    school = session.scalar(query)
    access = resolve(session, context)
    access.require(permission, school_id)
    if school is None:
        raise NotFound("School not found.")
    enforce_active = (permission != "academic.view") if require_active_school is None else require_active_school
    if enforce_active and school.status != ACTIVE:
        raise Conflict("School is not active.")
    return org, school, access


def _check_version(row: Any, expected_row_version: int, label: str) -> None:
    if row.row_version != expected_row_version:
        raise ConcurrentUpdate(f"{label} was modified by another request.")


def _validate_closed_interval(starts_on: date, ends_on: date, label: str = "period") -> None:
    s = date_value(starts_on, "starts_on")
    e = date_value(ends_on, "ends_on")
    if e < s:
        raise InvalidInput(f"{label} ends_on must be on or after starts_on.")


def _validate_half_open(
    effective_from: date | None,
    effective_to: date | None,
    *,
    required_from: bool = False,
) -> None:
    if required_from or effective_from is not None:
        effective_from = date_value(effective_from, "effective_from")
    if effective_to is not None:
        effective_to = date_value(effective_to, "effective_to")
    if effective_from is not None and effective_to is not None and effective_to <= effective_from:
        raise InvalidInput("effective_to must be strictly after effective_from.")


def _as_of_clause(model: Any, as_of: date | None):
    if as_of is None:
        return None
    d = date_value(as_of, "as_of")
    return (
        or_(model.effective_from.is_(None), model.effective_from <= d),
        or_(model.effective_to.is_(None), model.effective_to > d),
    )


def _require_config(
    session: Session,
    organization_id: int,
    school_id: int,
    config_id: int,
    *,
    for_update: bool = False,
) -> SchoolAcademicConfig:
    q = select(SchoolAcademicConfig).where(
        SchoolAcademicConfig.organization_id == organization_id,
        SchoolAcademicConfig.school_id == school_id,
        SchoolAcademicConfig.id == config_id,
    )
    if for_update:
        q = q.with_for_update()
    cfg = session.scalar(q)
    if cfg is None:
        raise NotFound("Academic configuration not found.")
    return cfg


def _assert_config_mutable(cfg: SchoolAcademicConfig, *, structural: bool = False) -> None:
    if cfg.status == ARCHIVED:
        raise Conflict("Archived academic configuration cannot be modified.")
    if structural and cfg.is_locked_for_history:
        raise Conflict(
            "Historical or in-use academic configuration cannot be destructively modified; "
            "create a new version instead."
        )


def _assert_no_active_lineage_overlap(
    session: Session, cfg: SchoolAcademicConfig
) -> None:
    """Refuse overlapping ACTIVE versions within the same config_code lineage."""
    others = session.scalars(
        select(SchoolAcademicConfig).where(
            SchoolAcademicConfig.organization_id == cfg.organization_id,
            SchoolAcademicConfig.school_id == cfg.school_id,
            SchoolAcademicConfig.config_code == cfg.config_code,
            SchoolAcademicConfig.status == ACTIVE,
            SchoolAcademicConfig.id != cfg.id,
        )
    ).all()
    for other in others:
        ends_after_other_start = cfg.effective_to is None or other.effective_from < cfg.effective_to
        other_ends_after_start = other.effective_to is None or cfg.effective_from < other.effective_to
        if ends_after_other_start and other_ends_after_start:
            raise Conflict(
                "An active academic configuration with overlapping effective dates "
                "already exists for this config_code lineage."
            )


def _assert_year_config_valid(
    session: Session,
    organization_id: int,
    school_id: int,
    starts_on: date,
    ends_on: date,
    config_id: int | None,
) -> SchoolAcademicConfig:
    if config_id is None:
        raise Conflict("An active academic year requires an active academic configuration.")
    cfg = _require_config(session, organization_id, school_id, config_id, for_update=True)
    if cfg.status != ACTIVE:
        raise Conflict("An active academic year requires an ACTIVE academic configuration.")
    if cfg.effective_from > starts_on or (
        cfg.effective_to is not None and cfg.effective_to <= ends_on
    ):
        raise Conflict(
            "Academic configuration effective dates do not cover the academic year."
        )
    return cfg


def _snapshot_config_departments(session: Session, cfg: SchoolAcademicConfig) -> None:
    """Backfill department_name_snapshot before locking/archiving a configuration."""
    depts = {
        d.id: d.name
        for d in session.scalars(
            select(AcademicDepartment).where(
                AcademicDepartment.organization_id == cfg.organization_id,
                AcademicDepartment.school_id == cfg.school_id,
            )
        ).all()
    }
    for st in session.scalars(
        select(AcademicStream).where(
            AcademicStream.organization_id == cfg.organization_id,
            AcademicStream.school_id == cfg.school_id,
            AcademicStream.config_id == cfg.id,
            AcademicStream.department_id.is_not(None),
            AcademicStream.department_name_snapshot.is_(None),
        )
    ).all():
        st.department_name_snapshot = depts.get(st.department_id)
    for cl in session.scalars(
        select(AcademicClass).where(
            AcademicClass.organization_id == cfg.organization_id,
            AcademicClass.school_id == cfg.school_id,
            AcademicClass.config_id == cfg.id,
            AcademicClass.department_id.is_not(None),
            AcademicClass.department_name_snapshot.is_(None),
        )
    ).all():
        cl.department_name_snapshot = depts.get(cl.department_id)

    # Pin School's active default TeachingMedium at CONFIG level if none is explicitly assigned yet
    from app.academics.extended_models import AcademicMediumAssignment, TeachingMedium

    has_cfg_medium = session.scalar(
        select(AcademicMediumAssignment.id).where(
            AcademicMediumAssignment.organization_id == cfg.organization_id,
            AcademicMediumAssignment.school_id == cfg.school_id,
            AcademicMediumAssignment.config_id == cfg.id,
            AcademicMediumAssignment.target_kind == "CONFIG",
            AcademicMediumAssignment.status == ACTIVE,
        )
    )
    if has_cfg_medium is None:
        default_med = session.scalar(
            select(TeachingMedium).where(
                TeachingMedium.organization_id == cfg.organization_id,
                TeachingMedium.school_id == cfg.school_id,
                TeachingMedium.is_default.is_(True),
                TeachingMedium.status == ACTIVE,
            )
        )
        if default_med is not None:
            session.add(
                AcademicMediumAssignment(
                    organization_id=cfg.organization_id,
                    school_id=cfg.school_id,
                    config_id=cfg.id,
                    medium_id=default_med.id,
                    medium_code_snapshot=default_med.medium_code,
                    medium_name_snapshot=default_med.name,
                    target_kind="CONFIG",
                    is_primary=True,
                    status=ACTIVE,
                    row_version=1,
                )
            )


def _require_active_department(
    session: Session, organization_id: int, school_id: int, department_id: int
) -> AcademicDepartment:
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
        raise InvalidInput("Inactive academic department cannot be assigned.")
    return dept


def _ensure_no_level_cycle(
    session: Session,
    organization_id: int,
    school_id: int,
    config_id: int,
    level_id: int | None,
    parent_level_id: int | None,
) -> None:
    seen: set[int] = set()
    if level_id is not None:
        seen.add(level_id)
    cursor = parent_level_id
    while cursor is not None:
        if cursor in seen:
            raise InvalidInput("Circular academic level hierarchy is not permitted.")
        seen.add(cursor)
        parent = session.scalar(
            select(AcademicLevel).where(
                AcademicLevel.organization_id == organization_id,
                AcademicLevel.school_id == school_id,
                AcademicLevel.config_id == config_id,
                AcademicLevel.id == cursor,
            )
        )
        if parent is None:
            raise NotFound("Parent academic level not found in this configuration.")
        if parent.status != ACTIVE and level_id is None:
            raise InvalidInput("Inactive parent academic level cannot be assigned.")
        cursor = parent.parent_level_id


# ---------------------------------------------------------------------------
# SCH-010: Boards & Starter Templates
# ---------------------------------------------------------------------------

def _overlap_days(a_from: date, a_to: date, b_from: date, b_to: date) -> int:
    """Shared days of two inclusive date ranges; adjacent ranges share none."""
    return max(0, (min(a_to, b_to) - max(a_from, b_from)).days + 1)


def config_lineage(session: Session, organization_id: int, school_id: int, config_id: int | None) -> str | None:
    """The configuration's ``config_code`` (all its versions are one lineage), compared as the collation does."""
    if config_id is None:
        return None
    return _require_config(session, organization_id, school_id, config_id).config_code.casefold()


def assert_year_dates_free(
    session: Session,
    organization_id: int,
    school_id: int,
    *,
    starts_on: date,
    ends_on: date,
    lineage: str | None,
    effective: bool,
    planning: bool = True,
    year_id: int | None = None,
    previous: tuple[date, date, str | None] | None = None,
    successor_of: int | None = None,
    lock: bool = True,
) -> None:
    """SCH-POLICY-002: which academic years may share dates in one School.

    ``planning``: two years may share dates only when each names a different configuration lineage.
    ``effective``: the year is, or is about to be, in effect. Working-day resolution has no configuration
    dimension, so no other year that is or was in effect may share a date with it.
    A year archived straight from DRAFT never took effect and is ignored. ``previous`` is the amended
    year's stored range and lineage: overlap already on record is tolerated but may never grow.
    ``successor_of`` (rollover) is a source year the new one may not overlap whatever its configuration.
    Callers that write hold the School row lock, so the locking read below sees every committed year.
    """
    query = select(AcademicYear).where(
        AcademicYear.organization_id == organization_id,
        AcademicYear.school_id == school_id,
        or_(AcademicYear.status != ARCHIVED, AcademicYear.activated_at.is_not(None)),
    ).order_by(AcademicYear.starts_on, AcademicYear.id)
    if year_id is not None:
        query = query.where(AcademicYear.id != year_id)
    if lock:
        query = query.with_for_update()
    for other in session.scalars(query).all():
        other_lineage = config_lineage(session, organization_id, school_id, other.academic_config_id)

        def clashes(mine: str | None) -> bool:
            same = mine is None or other_lineage is None or mine == other_lineage or other.id == successor_of
            return (planning and same) or (effective and other.activated_at is not None)

        now = _overlap_days(starts_on, ends_on, other.starts_on, other.ends_on) if clashes(lineage) else 0
        before = 0
        if previous is not None and clashes(previous[2]):
            before = _overlap_days(previous[0], previous[1], other.starts_on, other.ends_on)
        if now > before:
            span = f"academic year {other.year_code} ({other.starts_on.isoformat()} to {other.ends_on.isoformat()})"
            if effective and other.activated_at is not None:
                raise Conflict(
                    f"These dates overlap {span}, which is or has been in effect. "
                    "Only one academic year can apply to a School on any date."
                )
            raise Conflict(
                f"These dates overlap {span}. "
                "Years may share dates only when each uses a different academic configuration."
            )


def list_boards_and_templates_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    school_id: int,
    *,
    correlation_id: str | None = None,
) -> list[dict[str, Any]]:
    ctx = _context(session, user_id, organization_id, "academic.board.list", correlation_id)
    with session.begin():
        _require_school(session, ctx, school_id, "academic.view")
        boards = session.scalars(
            select(AcademicBoard).where(AcademicBoard.status == ACTIVE).order_by(AcademicBoard.id)
        ).all()
        templates = session.scalars(
            select(AcademicTemplate)
            .where(AcademicTemplate.status == ACTIVE, AcademicTemplate.organization_id.is_(None))
            .order_by(AcademicTemplate.id)
        ).all()  # product-seeded starters; Trust-owned templates have their own listing (TRUST-018)
        versions = session.scalars(
            select(AcademicTemplateVersion)
            .where(AcademicTemplateVersion.status == ACTIVE)
            .order_by(AcademicTemplateVersion.template_id, AcademicTemplateVersion.version_number.desc())
        ).all()
        latest_by_tmpl: dict[int, AcademicTemplateVersion] = {}
        for v in versions:
            latest_by_tmpl.setdefault(v.template_id, v)
        tmpls_by_board: dict[int, list[dict[str, Any]]] = {}
        for t in templates:
            v = latest_by_tmpl.get(t.id)
            tmpls_by_board.setdefault(t.board_id, []).append(
                {
                    "id": t.id,
                    "board_id": t.board_id,
                    "template_code": t.template_code,
                    "name": t.name,
                    "description": t.description,
                    "status": t.status,
                    "latest_version_id": v.id if v else None,
                    "latest_version_number": v.version_number if v else None,
                    "latest_version_label": v.version_label if v else None,
                }
            )
        return [
            {
                "id": b.id,
                "board_code": b.board_code,
                "name": b.name,
                "short_name": b.short_name,
                "description": b.description,
                "is_system": b.is_system,
                "status": b.status,
                "templates": tmpls_by_board.get(b.id, []),
            }
            for b in boards
        ]


def list_template_versions_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    school_id: int,
    template_id: int,
    *,
    correlation_id: str | None = None,
) -> list[AcademicTemplateVersion]:
    ctx = _context(session, user_id, organization_id, "academic.template.versions", correlation_id)
    with session.begin():
        _require_school(session, ctx, school_id, "academic.view")
        tmpl = session.get(AcademicTemplate, template_id)
        if tmpl is None or not template_visible(tmpl, organization_id):
            raise NotFound("Academic template not found.")
        return list(
            session.scalars(
                select(AcademicTemplateVersion)
                .where(AcademicTemplateVersion.template_id == template_id, AcademicTemplateVersion.status != DRAFT)
                .order_by(AcademicTemplateVersion.version_number.desc())
            ).all()
        )


def _next_config_version(
    session: Session, organization_id: int, school_id: int, config_code: str
) -> int:
    current = session.scalar(
        select(func.max(SchoolAcademicConfig.version_number)).where(
            SchoolAcademicConfig.organization_id == organization_id,
            SchoolAcademicConfig.school_id == school_id,
            SchoolAcademicConfig.config_code == config_code,
        )
    )
    return (current or 0) + 1


def create_config_from_template_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    school_id: int,
    *,
    template_version_id: int,
    config_code: str,
    name: str,
    effective_from: date,
    effective_to: date | None = None,
    activate: bool = False,
    correlation_id: str | None = None,
) -> SchoolAcademicConfig:
    ctx = _context(session, user_id, organization_id, "academic.config.from_template", correlation_id)
    if session.in_transaction():
        session.rollback()
    code = code_value(config_code, "config_code", 40)
    clean_name = text_value(name, "name", 160)
    _validate_half_open(effective_from, effective_to, required_from=True)

    with service_transaction(session):
        _require_school(session, ctx, school_id, "academic.manage", lock_school=True)
        cfg, _summary = apply_template_in_transaction(
            session, ctx, user_id, organization_id, school_id,
            template_version_id=template_version_id, code=code, clean_name=clean_name,
            effective_from=effective_from, effective_to=effective_to, activate=activate,
        )
        return cfg


def template_visible(tmpl: AcademicTemplate, organization_id: int) -> bool:
    """Product-seeded templates are visible to everyone; Trust-owned ones only inside their Trust (BR-01)."""
    return tmpl.organization_id is None or tmpl.organization_id == organization_id


def apply_template_in_transaction(
    session: Session,
    ctx: AuthContext,
    user_id: int,
    organization_id: int,
    school_id: int,
    *,
    template_version_id: int,
    code: str,
    clean_name: str,
    effective_from: date,
    effective_to: date | None,
    activate: bool,
    strict: bool | None = None,
) -> tuple[SchoolAcademicConfig, dict[str, Any]]:
    """Copy a published template version into a new School-owned configuration (SCH-010, TRUST-018).

    Runs inside the caller's transaction after the School has been authorized and locked. Returns the new
    configuration and a summary of what was created and reused. Nothing references the template afterwards
    except the provenance column ``source_template_version_id``.
    """
    _, _, _acc = _require_school(session, ctx, school_id, "academic.manage")  # defence in depth; callers have already done so
    # R2: adopting a template creates departments/streams/classes in bulk; fail closed while any
    # DEPARTMENT-level restriction of academic.manage is in force.
    _acc.require_unconfined("academic.manage", ("DEPARTMENT",), school_id)
    tv = session.get(AcademicTemplateVersion, template_version_id)
    if tv is None or tv.status != ACTIVE:
        raise NotFound("Active academic template version not found.")
    tmpl = session.get(AcademicTemplate, tv.template_id)
    if tmpl is None or tmpl.status != ACTIVE or not template_visible(tmpl, organization_id):
        raise NotFound("Active academic template not found.")
    # Trust-owned templates and the TRUST-018 adoption path refuse any clash with existing School masters.
    if strict is None:
        strict = tmpl.organization_id is not None
    payload = tv.structure_json or {}
    plan: dict[str, Any] | None = None
    if strict:
        from app.academics.trust_templates import plan_adoption, require_valid_structure

        payload = require_valid_structure(payload)
        plan = plan_adoption(
            session, organization_id, school_id, payload, config_code=code,
            effective_from=effective_from, effective_to=effective_to, activate=activate,
        )
        if plan["conflicts"]:
            raise Conflict(
                "The template cannot be adopted: "
                + "; ".join(f"{c['kind']} {c['code']} ({c['reason']})" for c in plan["conflicts"][:8])
            )

    now = session.scalar(select(UTC_NOW))
    ver = _next_config_version(session, organization_id, school_id, code)
    cfg = SchoolAcademicConfig(
        organization_id=organization_id,
        school_id=school_id,
        config_code=code,
        name=clean_name,
        version_number=ver,
        source_board_id=tmpl.board_id,
        source_template_version_id=tv.id,
        status=ACTIVE if activate else DRAFT,
        effective_from=effective_from,
        effective_to=effective_to,
        activated_at=now if activate else None,
        is_locked_for_history=False,
        created_by_user_id=user_id,
        row_version=1,
    )
    session.add(cfg)
    session.flush()
    if activate:
        _assert_no_active_lineage_overlap(session, cfg)

    # 1. Departments (long-lived at school level; reuse existing by code)
    dept_map: dict[str, tuple[int, str]] = {
        d.department_code: (d.id, d.name)
        for d in session.scalars(
            select(AcademicDepartment).where(
                AcademicDepartment.organization_id == organization_id,
                AcademicDepartment.school_id == school_id,
            )
        ).all()
    }
    for idx, d in enumerate(payload.get("departments", ()), start=1):
        d_code = code_value(d["department_code"], "department_code", 40)
        if d_code not in dept_map:
            d_name = text_value(d["name"], "name", 160)
            dept = AcademicDepartment(
                organization_id=organization_id,
                school_id=school_id,
                department_code=d_code,
                name=d_name,
                display_order=int(d.get("display_order", idx)),
                status=ACTIVE,
                row_version=1,
            )
            session.add(dept)
            session.flush()
            dept_map[d_code] = (dept.id, d_name)

    # 2. Streams (config-scoped)
    stream_map: dict[str, int] = {}
    for idx, st in enumerate(payload.get("streams", ()), start=1):
        s_code = code_value(st["stream_code"], "stream_code", 40)
        dept_info = dept_map.get(st.get("department_code", ""))
        stream = AcademicStream(
            organization_id=organization_id,
            school_id=school_id,
            config_id=cfg.id,
            department_id=dept_info[0] if dept_info else None,
            department_name_snapshot=dept_info[1] if dept_info else None,
            stream_code=s_code,
            name=text_value(st["name"], "name", 160),
            display_order=int(st.get("display_order", idx)),
            status=ACTIVE,
            row_version=1,
        )
        session.add(stream)
        session.flush()
        stream_map[s_code] = stream.id

    # 3. Levels (config-scoped)
    level_map: dict[str, int] = {}
    for idx, lv in enumerate(payload.get("levels", ()), start=1):
        l_code = code_value(lv["level_code"], "level_code", 40)
        level = AcademicLevel(
            organization_id=organization_id,
            school_id=school_id,
            config_id=cfg.id,
            parent_level_id=level_map.get(lv.get("parent_level_code", "")),
            level_code=l_code,
            name=text_value(lv["name"], "name", 160),
            display_order=int(lv.get("display_order", idx)),
            status=ACTIVE,
            row_version=1,
        )
        session.add(level)
        session.flush()
        level_map[l_code] = level.id

    # 4. Classes & Sections (config-scoped)
    class_ids: dict[str, int] = {}
    for idx, cl in enumerate(payload.get("classes", ()), start=1):
        c_code = code_value(cl["class_code"], "class_code", 40)
        dept_info = dept_map.get(cl.get("department_code", ""))
        cls = AcademicClass(
            organization_id=organization_id,
            school_id=school_id,
            config_id=cfg.id,
            level_id=level_map.get(cl.get("level_code", "")),
            department_id=dept_info[0] if dept_info else None,
            department_name_snapshot=dept_info[1] if dept_info else None,
            class_code=c_code,
            name=text_value(cl["name"], "name", 160),
            display_order=int(cl.get("display_order", idx)),
            allows_streams=bool(cl.get("allows_streams", False)),
            status=ACTIVE,
            row_version=1,
        )
        session.add(cls)
        session.flush()
        class_ids[c_code] = cls.id
        for s_idx, sec in enumerate(cl.get("sections", ()), start=1):
            section = AcademicSection(
                organization_id=organization_id,
                school_id=school_id,
                config_id=cfg.id,
                class_id=cls.id,
                stream_id=stream_map.get(sec.get("stream_code", "")),
                section_code=code_value(sec["section_code"], "section_code", 40),
                name=text_value(sec["name"], "name", 160),
                display_order=int(sec.get("display_order", s_idx)),
                capacity=sec.get("capacity"),
                status=ACTIVE,
                row_version=1,
            )
            session.add(section)

    from app.academics.trust_templates import apply_curriculum_payload

    summary = apply_curriculum_payload(
        session, organization_id, school_id, cfg, payload,
        dept_map=dept_map, stream_map=stream_map, level_map=level_map,
        class_codes=class_ids, strict=strict,
    )
    tenant_event(session, ctx, "academic.config.apply_template", cfg, changes={
            "config_code": cfg.config_code,
            "version_number": cfg.version_number,
            "template_version_id": tv.id,
            "status": cfg.status,
        })
    session.flush()
    session.refresh(cfg)
    if plan is not None:
        summary = {"created": plan["will_create"], "reused": plan["will_reuse"]}
    return cfg, summary


# ---------------------------------------------------------------------------
# SCH-010 / SCH-018: School Academic Configs & Versioning
# ---------------------------------------------------------------------------

def list_academic_configs_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    school_id: int,
    *,
    status: str | None = None,
    as_of: date | None = None,
    limit: int = 20,
    offset: int = 0,
    correlation_id: str | None = None,
) -> tuple[list[SchoolAcademicConfig], int]:
    if status is not None and status not in CONFIG_STATUSES:
        raise InvalidInput("status must be DRAFT, ACTIVE, or ARCHIVED.")
    ctx = _context(session, user_id, organization_id, "academic.config.list", correlation_id)
    with session.begin():
        _require_school(session, ctx, school_id, "academic.view")
        q = select(SchoolAcademicConfig).where(
            SchoolAcademicConfig.organization_id == organization_id,
            SchoolAcademicConfig.school_id == school_id,
        )
        if status is not None:
            q = q.where(SchoolAcademicConfig.status == status)
        if as_of is not None:
            d = date_value(as_of, "as_of")
            q = q.where(
                SchoolAcademicConfig.effective_from <= d,
                or_(SchoolAcademicConfig.effective_to.is_(None), SchoolAcademicConfig.effective_to > d),
            )
        total = session.scalar(select(func.count()).select_from(q.subquery())) or 0
        rows = session.scalars(
            q.order_by(SchoolAcademicConfig.effective_from.desc(), SchoolAcademicConfig.id.desc())
            .limit(limit)
            .offset(offset)
        ).all()
        return list(rows), total


def create_academic_config_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    school_id: int,
    *,
    config_code: str,
    name: str,
    effective_from: date,
    effective_to: date | None = None,
    source_config_id: int | None = None,
    source_board_id: int | None = None,
    correlation_id: str | None = None,
) -> SchoolAcademicConfig:
    ctx = _context(session, user_id, organization_id, "academic.config.create", correlation_id)
    if session.in_transaction():
        session.rollback()
    code = code_value(config_code, "config_code", 40)
    clean_name = text_value(name, "name", 160)
    _validate_half_open(effective_from, effective_to, required_from=True)

    with service_transaction(session):
        _, _, _acc = _require_school(session, ctx, school_id, "academic.manage", lock_school=True)
        src_cfg: SchoolAcademicConfig | None = None
        if source_config_id is not None:
            # R2: cloning copies classes/streams with their departments; fail closed under a DEPARTMENT restriction.
            _acc.require_unconfined("academic.manage", ("DEPARTMENT",), school_id)
            src_cfg = _require_config(session, organization_id, school_id, source_config_id)
        if source_board_id is not None and session.get(AcademicBoard, source_board_id) is None:
            raise NotFound("Academic board not found.")

        ver = _next_config_version(session, organization_id, school_id, code)
        cfg = SchoolAcademicConfig(
            organization_id=organization_id,
            school_id=school_id,
            config_code=code,
            name=clean_name,
            version_number=ver,
            source_board_id=source_board_id if source_board_id is not None else (src_cfg.source_board_id if src_cfg else None),
            source_template_version_id=src_cfg.source_template_version_id if src_cfg else None,
            status=DRAFT,
            effective_from=effective_from,
            effective_to=effective_to,
            is_locked_for_history=False,
            created_by_user_id=user_id,
            row_version=1,
        )
        session.add(cfg)
        session.flush()

        diag: dict[str, Any] | None = None
        if src_cfg is not None:
            diag = _clone_config_hierarchy(session, src_cfg, cfg)

        tenant_event(session, ctx, "academic.config.create", cfg, changes={"config_code": code, "version_number": ver, "source_config_id": source_config_id})
        session.flush()
        session.refresh(cfg)
        if diag is not None:
            setattr(cfg, "cloning_diagnostics", diag)
        return cfg


def _retired_master_skips(
    session: Session,
    src_cfg: SchoolAcademicConfig,
    *,
    include_medium_assignments: bool = True,
    include_curriculum_offerings: bool = True,
    include_subject_groups: bool = True,
) -> list[dict[str, Any]]:
    """What a copy of ``src_cfg`` cannot carry because its master is retired or inactive (F-14).

    One rule for rollover preview and for copying, so their counts agree (F-38).
    """
    from app.academics.extended_models import (
        AcademicMediumAssignment,
        AcademicSubject,
        CurriculumOffering,
        SubjectGroup,
        SubjectGroupItem,
        TeachingMedium,
    )

    org_id, school_id = src_cfg.organization_id, src_cfg.school_id
    skips: list[dict[str, Any]] = []
    inactive_departments = set(
        session.scalars(
            select(AcademicDepartment.id).where(
                AcademicDepartment.organization_id == org_id,
                AcademicDepartment.school_id == school_id,
                AcademicDepartment.status != ACTIVE,
            )
        ).all()
    )
    for model, kind in ((AcademicStream, "STREAM_DEPARTMENT"), (AcademicClass, "CLASS_DEPARTMENT")):
        for row_id, department_id in session.execute(
            select(model.id, model.department_id)
            .where(model.organization_id == org_id, model.school_id == school_id, model.config_id == src_cfg.id)
            .order_by(model.id)
        ).all():
            if department_id in inactive_departments:
                skips.append(
                    {"kind": kind, "source_id": row_id, "master_id": department_id, "reason": "INACTIVE_DEPARTMENT"}
                )
    if include_medium_assignments:
        for row_id, master_id in session.execute(
            select(AcademicMediumAssignment.id, AcademicMediumAssignment.medium_id)
            .join(TeachingMedium, TeachingMedium.id == AcademicMediumAssignment.medium_id)
            .where(
                AcademicMediumAssignment.organization_id == org_id,
                AcademicMediumAssignment.config_id == src_cfg.id,
                AcademicMediumAssignment.status == ACTIVE,
                TeachingMedium.status != ACTIVE,
            )
            .order_by(AcademicMediumAssignment.id)
        ).all():
            skips.append({"kind": "TEACHING_MEDIUM", "source_id": row_id, "master_id": master_id, "reason": "RETIRED_MASTER"})
    if include_curriculum_offerings:
        skipped_offerings: set[int] = set()
        for row_id, master_id in session.execute(
            select(CurriculumOffering.id, CurriculumOffering.subject_id)
            .join(AcademicSubject, AcademicSubject.id == CurriculumOffering.subject_id)
            .where(
                CurriculumOffering.organization_id == org_id,
                CurriculumOffering.config_id == src_cfg.id,
                CurriculumOffering.status == ACTIVE,
                AcademicSubject.status != ACTIVE,
            )
            .order_by(CurriculumOffering.id)
        ).all():
            skipped_offerings.add(row_id)
            skips.append({"kind": "ACADEMIC_SUBJECT", "source_id": row_id, "master_id": master_id, "reason": "RETIRED_MASTER"})
        if include_subject_groups and skipped_offerings:
            for row_id, offering_id in session.execute(
                select(SubjectGroupItem.id, SubjectGroupItem.offering_id)
                .join(SubjectGroup, SubjectGroup.id == SubjectGroupItem.group_id)
                .where(
                    SubjectGroupItem.organization_id == org_id,
                    SubjectGroupItem.config_id == src_cfg.id,
                    SubjectGroupItem.status == ACTIVE,
                    SubjectGroup.status == ACTIVE,
                    SubjectGroupItem.offering_id.in_(skipped_offerings),
                )
                .order_by(SubjectGroupItem.id)
            ).all():
                skips.append(
                    {"kind": "SUBJECT_GROUP_ITEM", "source_id": row_id, "master_id": offering_id, "reason": "OFFERING_NOT_COPIED"}
                )
    return skips


def _clone_config_hierarchy(
    session: Session,
    src_cfg: SchoolAcademicConfig,
    dst_cfg: SchoolAcademicConfig,
    *,
    include_medium_assignments: bool = True,
    include_curriculum_offerings: bool = True,
    include_subject_groups: bool = True,
    include_campus_associations: bool = True,
    include_facility_associations: bool = True,
) -> dict[str, Any]:
    skipped_retired_masters = _retired_master_skips(
        session,
        src_cfg,
        include_medium_assignments=include_medium_assignments,
        include_curriculum_offerings=include_curriculum_offerings,
        include_subject_groups=include_subject_groups,
    )
    dropped_departments = {
        s["master_id"] for s in skipped_retired_masters if s["reason"] == "INACTIVE_DEPARTMENT"
    }
    stream_id_map: dict[int, int] = {}
    for st in session.scalars(
        select(AcademicStream)
        .where(
            AcademicStream.organization_id == src_cfg.organization_id,
            AcademicStream.school_id == src_cfg.school_id,
            AcademicStream.config_id == src_cfg.id,
        )
        .order_by(AcademicStream.display_order, AcademicStream.id)
    ).all():
        new_st = AcademicStream(
            organization_id=dst_cfg.organization_id,
            school_id=dst_cfg.school_id,
            config_id=dst_cfg.id,
            department_id=None if st.department_id in dropped_departments else st.department_id,
            department_name_snapshot=None if st.department_id in dropped_departments else st.department_name_snapshot,
            stream_code=st.stream_code,
            name=st.name,
            display_order=st.display_order,
            status=st.status,
            row_version=1,
        )
        session.add(new_st)
        session.flush()
        stream_id_map[st.id] = new_st.id

    level_id_map: dict[int, int] = {}
    src_levels = list(
        session.scalars(
            select(AcademicLevel)
            .where(
                AcademicLevel.organization_id == src_cfg.organization_id,
                AcademicLevel.school_id == src_cfg.school_id,
                AcademicLevel.config_id == src_cfg.id,
            )
            .order_by(AcademicLevel.display_order, AcademicLevel.id)
        ).all()
    )
    # Create without parent first, then wire parent_level_id so any ordering works.
    for lv in src_levels:
        new_lv = AcademicLevel(
            organization_id=dst_cfg.organization_id,
            school_id=dst_cfg.school_id,
            config_id=dst_cfg.id,
            parent_level_id=None,
            level_code=lv.level_code,
            name=lv.name,
            display_order=lv.display_order,
            effective_from=lv.effective_from,
            effective_to=lv.effective_to,
            status=lv.status,
            row_version=1,
        )
        session.add(new_lv)
        session.flush()
        level_id_map[lv.id] = new_lv.id
    for lv in src_levels:
        if lv.parent_level_id is not None and lv.parent_level_id in level_id_map:
            cloned_lv = session.get(AcademicLevel, level_id_map[lv.id])
            if cloned_lv is not None:
                cloned_lv.parent_level_id = level_id_map[lv.parent_level_id]

    class_id_map: dict[int, int] = {}
    for cl in session.scalars(
        select(AcademicClass)
        .where(
            AcademicClass.organization_id == src_cfg.organization_id,
            AcademicClass.school_id == src_cfg.school_id,
            AcademicClass.config_id == src_cfg.id,
        )
        .order_by(AcademicClass.display_order, AcademicClass.id)
    ).all():
        new_cl = AcademicClass(
            organization_id=dst_cfg.organization_id,
            school_id=dst_cfg.school_id,
            config_id=dst_cfg.id,
            level_id=level_id_map.get(cl.level_id) if cl.level_id is not None else None,
            department_id=None if cl.department_id in dropped_departments else cl.department_id,
            department_name_snapshot=None if cl.department_id in dropped_departments else cl.department_name_snapshot,
            class_code=cl.class_code,
            name=cl.name,
            display_order=cl.display_order,
            allows_streams=cl.allows_streams,
            effective_from=cl.effective_from,
            effective_to=cl.effective_to,
            status=cl.status,
            row_version=1,
        )
        session.add(new_cl)
        session.flush()
        class_id_map[cl.id] = new_cl.id

    section_id_map: dict[int, int] = {}
    for sec in session.scalars(
        select(AcademicSection)
        .where(
            AcademicSection.organization_id == src_cfg.organization_id,
            AcademicSection.school_id == src_cfg.school_id,
            AcademicSection.config_id == src_cfg.id,
        )
        .order_by(AcademicSection.display_order, AcademicSection.id)
    ).all():
        new_sec = AcademicSection(
            organization_id=dst_cfg.organization_id,
            school_id=dst_cfg.school_id,
            config_id=dst_cfg.id,
            class_id=class_id_map[sec.class_id],
            stream_id=stream_id_map.get(sec.stream_id) if sec.stream_id is not None else None,
            section_code=sec.section_code,
            name=sec.name,
            display_order=sec.display_order,
            capacity=sec.capacity,
            effective_from=sec.effective_from,
            effective_to=sec.effective_to,
            status=sec.status,
            row_version=1,
        )
        session.add(new_sec)
        session.flush()
        section_id_map[sec.id] = new_sec.id

    from app.academics.extended_models import (
        AcademicMediumAssignment,
        AcademicSubject,
        CurriculumOffering,
        SubjectGroup,
        SubjectGroupItem,
        TeachingMedium,
    )

    if include_medium_assignments:
        active_medium_ids = set(
            session.scalars(
                select(TeachingMedium.id).where(
                    TeachingMedium.organization_id == src_cfg.organization_id,
                    TeachingMedium.school_id == src_cfg.school_id,
                    TeachingMedium.status == ACTIVE,
                )
            ).all()
        )
        for med in session.scalars(
            select(AcademicMediumAssignment)
            .where(
                AcademicMediumAssignment.organization_id == src_cfg.organization_id,
                AcademicMediumAssignment.school_id == src_cfg.school_id,
                AcademicMediumAssignment.config_id == src_cfg.id,
                AcademicMediumAssignment.status == ACTIVE,
            )
            .order_by(AcademicMediumAssignment.id)
        ).all():
            if med.medium_id not in active_medium_ids:
                continue
            session.add(
                AcademicMediumAssignment(
                    organization_id=dst_cfg.organization_id,
                    school_id=dst_cfg.school_id,
                    config_id=dst_cfg.id,
                    medium_id=med.medium_id,
                    medium_code_snapshot=med.medium_code_snapshot,
                    medium_name_snapshot=med.medium_name_snapshot,
                    target_kind=med.target_kind,
                    class_id=class_id_map.get(med.class_id) if med.class_id is not None else None,
                    stream_id=stream_id_map.get(med.stream_id) if med.stream_id is not None else None,
                    section_id=section_id_map.get(med.section_id) if med.section_id is not None else None,
                    is_primary=med.is_primary,
                    status=med.status,
                    row_version=1,
                )
            )

    offering_id_map: dict[int, int] = {}
    if include_curriculum_offerings:
        active_subject_ids = set(
            session.scalars(
                select(AcademicSubject.id).where(
                    AcademicSubject.organization_id == src_cfg.organization_id,
                    AcademicSubject.school_id == src_cfg.school_id,
                    AcademicSubject.status == ACTIVE,
                )
            ).all()
        )
        for off in session.scalars(
            select(CurriculumOffering)
            .where(
                CurriculumOffering.organization_id == src_cfg.organization_id,
                CurriculumOffering.school_id == src_cfg.school_id,
                CurriculumOffering.config_id == src_cfg.id,
                CurriculumOffering.status == ACTIVE,
            )
            .order_by(CurriculumOffering.display_order, CurriculumOffering.id)
        ).all():
            if off.subject_id not in active_subject_ids:
                continue
            new_off = CurriculumOffering(
                organization_id=dst_cfg.organization_id,
                school_id=dst_cfg.school_id,
                config_id=dst_cfg.id,
                subject_id=off.subject_id,
                subject_code_snapshot=off.subject_code_snapshot,
                subject_name_snapshot=off.subject_name_snapshot,
                level_id=level_id_map.get(off.level_id) if off.level_id is not None else None,
                class_id=class_id_map.get(off.class_id) if off.class_id is not None else None,
                stream_id=stream_id_map.get(off.stream_id) if off.stream_id is not None else None,
                section_id=section_id_map.get(off.section_id) if off.section_id is not None else None,
                offering_type=off.offering_type,
                display_order=off.display_order,
                status=off.status,
                row_version=1,
            )
            session.add(new_off)
            session.flush()
            offering_id_map[off.id] = new_off.id

    group_id_map: dict[int, int] = {}
    if include_subject_groups and include_curriculum_offerings:
        for grp in session.scalars(
            select(SubjectGroup)
            .where(
                SubjectGroup.organization_id == src_cfg.organization_id,
                SubjectGroup.school_id == src_cfg.school_id,
                SubjectGroup.config_id == src_cfg.id,
                SubjectGroup.status == ACTIVE,
            )
            .order_by(SubjectGroup.display_order, SubjectGroup.id)
        ).all():
            new_grp = SubjectGroup(
                organization_id=dst_cfg.organization_id,
                school_id=dst_cfg.school_id,
                config_id=dst_cfg.id,
                group_code=grp.group_code,
                name=grp.name,
                group_kind=grp.group_kind,
                class_id=class_id_map.get(grp.class_id) if grp.class_id is not None else None,
                stream_id=stream_id_map.get(grp.stream_id) if grp.stream_id is not None else None,
                min_select=grp.min_select,
                max_select=grp.max_select,
                display_order=grp.display_order,
                status=grp.status,
                row_version=1,
            )
            session.add(new_grp)
            session.flush()
            group_id_map[grp.id] = new_grp.id

        for item in session.scalars(
            select(SubjectGroupItem)
            .where(
                SubjectGroupItem.organization_id == src_cfg.organization_id,
                SubjectGroupItem.school_id == src_cfg.school_id,
                SubjectGroupItem.config_id == src_cfg.id,
                SubjectGroupItem.status == ACTIVE,
            )
            .order_by(SubjectGroupItem.display_order, SubjectGroupItem.id)
        ).all():
            if item.group_id in group_id_map and item.offering_id in offering_id_map:
                session.add(
                    SubjectGroupItem(
                        organization_id=dst_cfg.organization_id,
                        school_id=dst_cfg.school_id,
                        config_id=dst_cfg.id,
                        group_id=group_id_map[item.group_id],
                        offering_id=offering_id_map[item.offering_id],
                        display_order=item.display_order,
                        status=ACTIVE,
                        row_version=1,
                    )
                )

    from app.academics.planning_service import clone_planning_associations

    diag = clone_planning_associations(
        session,
        src_cfg,
        dst_cfg,
        level_map=level_id_map,
        class_map=class_id_map,
        stream_map=stream_id_map,
        section_map=section_id_map,
        include_campus_associations=include_campus_associations,
        include_facility_associations=include_facility_associations,
    )
    if skipped_retired_masters:
        diag["skipped_retired_masters"] = skipped_retired_masters
    return diag


def get_academic_config_detail_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    school_id: int,
    config_id: int,
    *,
    as_of: date | None = None,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    ctx = _context(session, user_id, organization_id, "academic.config.get", correlation_id)
    with session.begin():
        _require_school(session, ctx, school_id, "academic.view")
        cfg = _require_config(session, organization_id, school_id, config_id)
        levels_q = select(AcademicLevel).where(
            AcademicLevel.organization_id == organization_id,
            AcademicLevel.school_id == school_id,
            AcademicLevel.config_id == config_id,
        )
        classes_q = select(AcademicClass).where(
            AcademicClass.organization_id == organization_id,
            AcademicClass.school_id == school_id,
            AcademicClass.config_id == config_id,
        )
        sections_q = select(AcademicSection).where(
            AcademicSection.organization_id == organization_id,
            AcademicSection.school_id == school_id,
            AcademicSection.config_id == config_id,
        )
        if as_of is not None:
            levels_q = levels_q.where(*_as_of_clause(AcademicLevel, as_of))
            classes_q = classes_q.where(*_as_of_clause(AcademicClass, as_of))
            sections_q = sections_q.where(*_as_of_clause(AcademicSection, as_of))
        return {
            "config": cfg,
            "levels": list(session.scalars(levels_q.order_by(AcademicLevel.display_order, AcademicLevel.id)).all()),
            "streams": list(
                session.scalars(
                    select(AcademicStream)
                    .where(
                        AcademicStream.organization_id == organization_id,
                        AcademicStream.school_id == school_id,
                        AcademicStream.config_id == config_id,
                    )
                    .order_by(AcademicStream.display_order, AcademicStream.id)
                ).all()
            ),
            "classes": list(session.scalars(classes_q.order_by(AcademicClass.display_order, AcademicClass.id)).all()),
            "sections": list(session.scalars(sections_q.order_by(AcademicSection.display_order, AcademicSection.id)).all()),
        }


def update_academic_config_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    school_id: int,
    config_id: int,
    *,
    expected_row_version: int,
    name: str | None = _UNCHANGED,
    effective_from: date | None = _UNCHANGED,
    effective_to: date | None = _UNCHANGED,
    correlation_id: str | None = None,
) -> SchoolAcademicConfig:
    ctx = _context(session, user_id, organization_id, "academic.config.update", correlation_id)
    if session.in_transaction():
        session.rollback()
    with service_transaction(session):
        _require_school(session, ctx, school_id, "academic.manage", lock_school=True)
        cfg = _require_config(session, organization_id, school_id, config_id, for_update=True)
        _check_version(cfg, expected_row_version, "SchoolAcademicConfig")
        _assert_config_mutable(cfg, structural=False)
        before = {"name": cfg.name, "effective_from": cfg.effective_from, "effective_to": cfg.effective_to}
        if name is not _UNCHANGED:
            cfg.name = text_value(name, "name", 160)
        if effective_from is not _UNCHANGED:
            if cfg.is_locked_for_history:
                raise Conflict("Cannot change effective_from of a historical/in-use configuration.")
            cfg.effective_from = date_value(effective_from, "effective_from")
        if effective_to is not _UNCHANGED:
            cfg.effective_to = date_value(effective_to, "effective_to") if effective_to is not None else None
        _validate_half_open(cfg.effective_from, cfg.effective_to, required_from=True)
        if cfg.status == ACTIVE:
            _assert_no_active_lineage_overlap(session, cfg)
            for active_yr in session.scalars(
                select(AcademicYear).where(
                    AcademicYear.organization_id == organization_id,
                    AcademicYear.school_id == school_id,
                    AcademicYear.academic_config_id == cfg.id,
                    AcademicYear.status == ACTIVE,
                )
            ).all():
                _assert_year_config_valid(
                    session, organization_id, school_id, active_yr.starts_on, active_yr.ends_on, cfg.id
                )
        after = {"name": cfg.name, "effective_from": cfg.effective_from, "effective_to": cfg.effective_to}
        diff = _diff_changes(before, after)
        if diff:
            tenant_event(session, ctx, "academic.config.update", cfg, changes=diff)
        session.flush()
        session.refresh(cfg)
        return cfg


def transition_academic_config_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    school_id: int,
    config_id: int,
    *,
    action: str,
    expected_row_version: int,
    correlation_id: str | None = None,
) -> SchoolAcademicConfig:
    if action not in {"ACTIVATE", "ARCHIVE"}:
        raise InvalidInput("action must be ACTIVATE or ARCHIVE.")
    ctx = _context(session, user_id, organization_id, f"academic.config.{action.lower()}", correlation_id)
    if session.in_transaction():
        session.rollback()
    with service_transaction(session):
        _require_school(session, ctx, school_id, "academic.manage", lock_school=True)
        cfg = _require_config(session, organization_id, school_id, config_id, for_update=True)
        _check_version(cfg, expected_row_version, "SchoolAcademicConfig")
        now = session.scalar(select(UTC_NOW))
        old_status = cfg.status
        if action == "ACTIVATE":
            if cfg.status != DRAFT:
                raise Conflict("Only a DRAFT academic configuration can be activated.")
            _assert_no_active_lineage_overlap(session, cfg)
            require_consistent(session, cfg)
            from app.academics.extended_models import SubjectGroup, SubjectGroupItem

            active_groups = list(
                session.scalars(
                    select(SubjectGroup).where(
                        SubjectGroup.organization_id == organization_id,
                        SubjectGroup.school_id == school_id,
                        SubjectGroup.config_id == cfg.id,
                        SubjectGroup.status == ACTIVE,
                    )
                ).all()
            )
            for grp in active_groups:
                cnt = len(
                    session.scalars(
                        select(SubjectGroupItem.id).where(
                            SubjectGroupItem.organization_id == organization_id,
                            SubjectGroupItem.school_id == school_id,
                            SubjectGroupItem.config_id == cfg.id,
                            SubjectGroupItem.group_id == grp.id,
                            SubjectGroupItem.status == ACTIVE,
                        )
                    ).all()
                )
                if cnt < grp.min_select:
                    raise Conflict(
                        f"Subject group {grp.group_code} requires at least {grp.min_select} active offerings before activation."
                    )
            cfg.status = ACTIVE
            cfg.activated_at = now
        else:
            if cfg.status == ARCHIVED:
                raise Conflict("Academic configuration is already archived.")
            if session.scalar(
                select(AcademicYear.id).where(
                    AcademicYear.organization_id == organization_id,
                    AcademicYear.school_id == school_id,
                    AcademicYear.academic_config_id == cfg.id,
                    AcademicYear.status == ACTIVE,
                )
            ) is not None:
                raise Conflict("Cannot archive an academic configuration used by an active academic year.")
            _snapshot_config_departments(session, cfg)
            cfg.status = ARCHIVED
            cfg.archived_at = now
            cfg.is_locked_for_history = True
        tenant_event(session, ctx, f"academic.config.{action.lower()}", cfg, changes={"status": [old_status, cfg.status]})
        session.flush()
        session.refresh(cfg)
        return cfg


# ---------------------------------------------------------------------------
# SCH-011: Academic Years, Terms & Calendars
# ---------------------------------------------------------------------------

def _year_timezone_meta(school: School, org: Organization) -> tuple[str, bool]:
    if school.timezone:
        return school.timezone, False
    return org.timezone, True


def _serialize_year(year: AcademicYear, school: School, org: Organization) -> dict[str, Any]:
    eff_tz, inherited = _year_timezone_meta(school, org)
    return {
        "id": year.id,
        "organization_id": year.organization_id,
        "school_id": year.school_id,
        "academic_config_id": year.academic_config_id,
        "year_code": year.year_code,
        "name": year.name,
        "starts_on": year.starts_on,
        "ends_on": year.ends_on,
        "status": year.status,
        "calendar_timezone": year.calendar_timezone,
        "effective_timezone": eff_tz,
        "timezone_inherited": inherited,
        "calendar_settings_json": year.calendar_settings_json,
        "activated_at": year.activated_at,
        "closed_at": year.closed_at,
        "created_at": year.created_at,
        "updated_at": year.updated_at,
        "row_version": year.row_version,
    }


def list_academic_years_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    school_id: int,
    *,
    status: str | None = None,
    as_of: date | None = None,
    limit: int = 20,
    offset: int = 0,
    correlation_id: str | None = None,
) -> tuple[list[dict[str, Any]], int]:
    if status is not None and status not in ACADEMIC_YEAR_STATUSES:
        raise InvalidInput("Invalid academic year status.")
    ctx = _context(session, user_id, organization_id, "academic.year.list", correlation_id)
    with session.begin():
        org, school, access = _require_school(session, ctx, school_id, "academic.view")
        q = select(AcademicYear).where(
            AcademicYear.organization_id == organization_id,
            AcademicYear.school_id == school_id,
        )
        if status is not None:
            q = q.where(AcademicYear.status == status)
        if as_of is not None:
            d = date_value(as_of, "as_of")
            q = q.where(AcademicYear.starts_on <= d, AcademicYear.ends_on >= d)
        rows = [
            r
            for r in session.scalars(
                q.order_by(AcademicYear.starts_on.desc(), AcademicYear.id.desc())
            ).all()
            if access.allows_resource("academic.view", school_id, "ACADEMIC_YEAR", r.id)
        ]
        total = len(rows)
        return [_serialize_year(r, school, org) for r in rows[offset : offset + limit]], total


_RESERVED_CALENDAR_SETTING_KEYS = frozenset(
    {
        "working_days",
        "day_start_time",
        "day_end_time",
        "default_week_start_day",
        "shifts",
        "working_pattern",
    }
)


def _reserved_keys_in(value: Any, depth: int = 0) -> list[str]:
    """Reserved operating-schedule keys anywhere in the JSON, whatever their case or spacing.

    Free-form calendar settings are descriptive only; they must not become a second place where
    working days, hours, shifts or patterns are decided (RISK-SF-002).
    """
    found: list[str] = []
    if depth > 8:
        raise InvalidInput("calendar_settings_json is nested too deeply.")
    if isinstance(value, dict):
        for key, inner in value.items():
            normalised = str(key).strip().lower().replace("-", "_").replace(" ", "_")
            if normalised in _RESERVED_CALENDAR_SETTING_KEYS:
                found.append(str(key))
            found.extend(_reserved_keys_in(inner, depth + 1))
    elif isinstance(value, list):
        for inner in value:
            found.extend(_reserved_keys_in(inner, depth + 1))
    return found


def _validate_calendar_settings_json(payload: dict[str, Any] | None) -> dict[str, Any] | None:
    if payload is None:
        return None
    if not isinstance(payload, dict):
        raise InvalidInput("calendar_settings_json must be a JSON object.")
    blocked = sorted(set(_reserved_keys_in(payload)))
    if blocked:
        raise InvalidInput(
            f"Reserved working-pattern keys ({', '.join(blocked)}) must be configured via typed School settings/policies."
        )
    return payload


def create_academic_year_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    school_id: int,
    *,
    year_code: str,
    name: str,
    starts_on: date,
    ends_on: date,
    academic_config_id: int | None = None,
    calendar_settings_json: dict[str, Any] | None = None,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    ctx = _context(session, user_id, organization_id, "academic.year.create", correlation_id)
    if session.in_transaction():
        session.rollback()
    code = code_value(year_code, "year_code", 40)
    clean_name = text_value(name, "name", 120)
    _validate_closed_interval(starts_on, ends_on, "academic_year")
    clean_cal_settings = _validate_calendar_settings_json(calendar_settings_json)

    with service_transaction(session):
        org, school, _ = _require_school(session, ctx, school_id, "academic_calendar.manage", lock_school=True)
        dup = session.scalar(
            select(AcademicYear.id).where(
                AcademicYear.organization_id == organization_id,
                AcademicYear.school_id == school_id,
                AcademicYear.year_code == code,
            )
        )
        if dup is not None:
            raise Conflict("year_code already exists for this School.")
        if academic_config_id is not None:
            _require_config(session, organization_id, school_id, academic_config_id)
        assert_year_dates_free(
            session, organization_id, school_id, starts_on=starts_on, ends_on=ends_on,
            lineage=config_lineage(session, organization_id, school_id, academic_config_id), effective=False,
        )
        eff_tz, _ = _year_timezone_meta(school, org)
        year = AcademicYear(
            organization_id=organization_id,
            school_id=school_id,
            academic_config_id=academic_config_id,
            year_code=code,
            name=clean_name,
            starts_on=starts_on,
            ends_on=ends_on,
            status=DRAFT,
            calendar_timezone=eff_tz,
            calendar_settings_json=clean_cal_settings,
            row_version=1,
        )
        session.add(year)
        session.flush()
        tenant_event(session, ctx, "academic.year.create", year, changes={"year_code": code, "starts_on": starts_on, "ends_on": ends_on})
        session.flush()
        session.refresh(year)
        return _serialize_year(year, school, org)


def get_academic_year_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    school_id: int,
    year_id: int,
    *,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    ctx = _context(session, user_id, organization_id, "academic.year.get", correlation_id)
    with session.begin():
        org, school, access = _require_school(session, ctx, school_id, "academic.view")
        access.require_resource("academic.view", school_id, "ACADEMIC_YEAR", year_id)
        year = session.scalar(
            select(AcademicYear).where(
                AcademicYear.organization_id == organization_id,
                AcademicYear.school_id == school_id,
                AcademicYear.id == year_id,
            )
        )
        if year is None:
            raise NotFound("Academic year not found.")
        return _serialize_year(year, school, org)


def _require_year(
    session: Session,
    organization_id: int,
    school_id: int,
    year_id: int,
    *,
    for_update: bool = False,
) -> AcademicYear:
    q = select(AcademicYear).where(
        AcademicYear.organization_id == organization_id,
        AcademicYear.school_id == school_id,
        AcademicYear.id == year_id,
    )
    if for_update:
        q = q.with_for_update()
    year = session.scalar(q)
    if year is None:
        raise NotFound("Academic year not found.")
    return year


def update_academic_year_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    school_id: int,
    year_id: int,
    *,
    expected_row_version: int,
    name: str | None = _UNCHANGED,
    starts_on: date | None = _UNCHANGED,
    ends_on: date | None = _UNCHANGED,
    academic_config_id: int | None = _UNCHANGED,
    calendar_settings_json: dict[str, Any] | None = _UNCHANGED,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    ctx = _context(session, user_id, organization_id, "academic.year.update", correlation_id)
    if session.in_transaction():
        session.rollback()
    with service_transaction(session):
        org, school, access = _require_school(session, ctx, school_id, "academic_calendar.manage", lock_school=True)
        access.require_resource("academic_calendar.manage", school_id, "ACADEMIC_YEAR", year_id)
        year = _require_year(session, organization_id, school_id, year_id, for_update=True)
        _check_version(year, expected_row_version, "AcademicYear")
        if year.status in (CLOSED, ARCHIVED):
            raise Conflict("Closed or archived academic year cannot be modified.")

        before = {
            "name": year.name,
            "starts_on": year.starts_on,
            "ends_on": year.ends_on,
            "academic_config_id": year.academic_config_id,
            "calendar_settings_json": year.calendar_settings_json,
        }
        if name is not _UNCHANGED:
            year.name = text_value(name, "name", 120)
        if starts_on is not _UNCHANGED:
            year.starts_on = date_value(starts_on, "starts_on")
        if ends_on is not _UNCHANGED:
            year.ends_on = date_value(ends_on, "ends_on")
        _validate_closed_interval(year.starts_on, year.ends_on, "academic_year")
        if academic_config_id is not _UNCHANGED:
            if academic_config_id is not None:
                _require_config(session, organization_id, school_id, academic_config_id)
            if academic_config_id != year.academic_config_id:
                _refuse_config_swap_over_capacity(session, organization_id, school_id, year.id, academic_config_id)
                _refuse_config_swap_with_teaching(session, organization_id, school_id, year.id)
            year.academic_config_id = academic_config_id
        if year.status == ACTIVE:
            active_cfg = _assert_year_config_valid(
                session, organization_id, school_id, year.starts_on, year.ends_on, year.academic_config_id
            )
            if before["academic_config_id"] != year.academic_config_id:
                # F-11: a configuration swapped onto an ACTIVE year governs history from now on, so it is
                # snapshotted and locked exactly as on year activation.
                _snapshot_config_departments(session, active_cfg)
                active_cfg.is_locked_for_history = True
        if calendar_settings_json is not _UNCHANGED:
            year.calendar_settings_json = _validate_calendar_settings_json(calendar_settings_json)

        # Ensure existing terms and calendar entries stay within updated year bounds.
        out_of_bounds = session.scalar(
            select(AcademicTerm.id).where(
                AcademicTerm.organization_id == organization_id,
                AcademicTerm.school_id == school_id,
                AcademicTerm.academic_year_id == year.id,
                or_(AcademicTerm.starts_on < year.starts_on, AcademicTerm.ends_on > year.ends_on),
            )
        )
        if out_of_bounds is not None:
            raise Conflict("Existing terms fall outside the updated academic year dates.")
        entry_oob = session.scalar(
            select(AcademicCalendarEntry.id).where(
                AcademicCalendarEntry.organization_id == organization_id,
                AcademicCalendarEntry.school_id == school_id,
                AcademicCalendarEntry.academic_year_id == year.id,
                or_(
                    AcademicCalendarEntry.starts_on < year.starts_on,
                    AcademicCalendarEntry.ends_on > year.ends_on,
                ),
            )
        )
        if entry_oob is not None:
            raise Conflict("Existing calendar entries fall outside the updated academic year dates.")
        if (year.starts_on, year.ends_on) != (before["starts_on"], before["ends_on"]):
            _refuse_stranding_year_patterns(session, year)
        moved = (year.starts_on, year.ends_on, year.academic_config_id) != (
            before["starts_on"], before["ends_on"], before["academic_config_id"]
        )
        if moved:
            assert_year_dates_free(
                session, organization_id, school_id, starts_on=year.starts_on, ends_on=year.ends_on,
                lineage=config_lineage(session, organization_id, school_id, year.academic_config_id),
                effective=year.status == ACTIVE, year_id=year.id,
                previous=(
                    before["starts_on"], before["ends_on"],
                    config_lineage(session, organization_id, school_id, before["academic_config_id"]),
                ),
            )

        after = {
            "name": year.name,
            "starts_on": year.starts_on,
            "ends_on": year.ends_on,
            "academic_config_id": year.academic_config_id,
            "calendar_settings_json": year.calendar_settings_json,
        }
        diff = _diff_changes(before, after)
        if diff:
            tenant_event(session, ctx, "academic.year.update", year, changes=diff)
        session.flush()
        session.refresh(year)
        return _serialize_year(year, school, org)


def _refuse_config_swap_with_teaching(
    session: Session, organization_id: int, school_id: int, year_id: int
) -> None:
    """Teaching assignments name the classes of the year's configuration (the foreign key would
    refuse the change anyway, but not with an explanation)."""
    if session.scalar(
        select(StaffTeachingAssignment.id)
        .where(
            StaffTeachingAssignment.organization_id == organization_id,
            StaffTeachingAssignment.school_id == school_id,
            StaffTeachingAssignment.academic_year_id == year_id,
        )
        .limit(1)
    ) is not None:
        raise Conflict("The academic year's configuration cannot change once teaching is assigned in it.")


def _refuse_config_swap_over_capacity(
    session: Session, organization_id: int, school_id: int, year_id: int, new_config_id: int | None
) -> None:
    """F-27: capacity plans stay bound to the configuration they were planned against.

    Plans are never remapped, so a swap that would orphan a live or historically authoritative
    plan is refused.
    """
    from app.academics.planning_models import AcademicCapacityPlan

    stmt = select(AcademicCapacityPlan.id).where(
        AcademicCapacityPlan.organization_id == organization_id,
        AcademicCapacityPlan.school_id == school_id,
        AcademicCapacityPlan.academic_year_id == year_id,
        or_(
            AcademicCapacityPlan.status.in_(("DRAFT", "PENDING_APPROVAL", "APPROVED")),
            AcademicCapacityPlan.approved_capacity.is_not(None) & (AcademicCapacityPlan.status == "RETIRED"),
        ),
    )
    if new_config_id is not None:
        stmt = stmt.where(AcademicCapacityPlan.config_id != new_config_id)
    if session.scalar(stmt.limit(1).with_for_update()) is not None:
        raise Conflict(
            "Capacity plans of this academic year belong to another configuration; "
            "retire them before changing the year's configuration."
        )


def transition_academic_year_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    school_id: int,
    year_id: int,
    *,
    action: str,
    expected_row_version: int,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    if action not in {"ACTIVATE", "CLOSE", "ARCHIVE"}:
        raise InvalidInput("action must be ACTIVATE, CLOSE, or ARCHIVE.")
    ctx = _context(session, user_id, organization_id, f"academic.year.{action.lower()}", correlation_id)
    if session.in_transaction():
        session.rollback()
    with service_transaction(session):
        org, school, access = _require_school(session, ctx, school_id, "academic_calendar.manage", lock_school=True)
        access.require_resource("academic_calendar.manage", school_id, "ACADEMIC_YEAR", year_id)
        year = _require_year(session, organization_id, school_id, year_id, for_update=True)
        _check_version(year, expected_row_version, "AcademicYear")
        now = session.scalar(select(UTC_NOW))
        old_status = year.status
        if action == "ACTIVATE":
            if year.status != DRAFT:
                raise Conflict("Only a DRAFT academic year can be activated.")
            cfg = _assert_year_config_valid(
                session, organization_id, school_id, year.starts_on, year.ends_on, year.academic_config_id
            )
            assert_year_dates_free(
                session, organization_id, school_id, starts_on=year.starts_on, ends_on=year.ends_on,
                lineage=cfg.config_code.casefold(), effective=True, planning=False, year_id=year.id,
            )
            _snapshot_config_departments(session, cfg)
            cfg.is_locked_for_history = True
            year.status = ACTIVE
            year.activated_at = now
        elif action == "CLOSE":
            if year.status != ACTIVE:
                raise Conflict("Only an ACTIVE academic year can be closed.")
            year.status = CLOSED
            year.closed_at = now
        else:
            if year.status not in (DRAFT, CLOSED):
                raise Conflict("Only a DRAFT or CLOSED academic year can be archived.")
            year.status = ARCHIVED
        tenant_event(session, ctx, f"academic.year.{action.lower()}", year, changes={"status": [old_status, year.status]})
        session.flush()
        session.refresh(year)
        return _serialize_year(year, school, org)


def list_terms_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    school_id: int,
    year_id: int,
    *,
    correlation_id: str | None = None,
) -> list[AcademicTerm]:
    ctx = _context(session, user_id, organization_id, "academic.term.list", correlation_id)
    with session.begin():
        _o, _s, _acc = _require_school(session, ctx, school_id, "academic.view")
        _acc.require_resource("academic.view", school_id, "ACADEMIC_YEAR", year_id)  # R2 resource scope
        _require_year(session, organization_id, school_id, year_id)
        return list(
            session.scalars(
                select(AcademicTerm)
                .where(
                    AcademicTerm.organization_id == organization_id,
                    AcademicTerm.school_id == school_id,
                    AcademicTerm.academic_year_id == year_id,
                )
                .order_by(AcademicTerm.display_order, AcademicTerm.starts_on, AcademicTerm.id)
            ).all()
        )


def create_term_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    school_id: int,
    year_id: int,
    *,
    term_code: str,
    name: str,
    starts_on: date,
    ends_on: date,
    display_order: int = 1,
    correlation_id: str | None = None,
) -> AcademicTerm:
    ctx = _context(session, user_id, organization_id, "academic.term.create", correlation_id)
    if session.in_transaction():
        session.rollback()
    code = code_value(term_code, "term_code", 40)
    clean_name = text_value(name, "name", 120)
    _validate_closed_interval(starts_on, ends_on, "academic_term")

    with service_transaction(session):
        _o, _s, _acc = _require_school(session, ctx, school_id, "academic_calendar.manage", lock_school=True)
        _acc.require_resource("academic_calendar.manage", school_id, "ACADEMIC_YEAR", year_id)  # R2 resource scope
        year = _require_year(session, organization_id, school_id, year_id, for_update=True)
        if year.status in (CLOSED, ARCHIVED):
            raise Conflict("Cannot add terms to a closed or archived academic year.")
        if starts_on < year.starts_on or ends_on > year.ends_on:
            raise InvalidInput("Term dates must fall within the academic year.")
        dup = session.scalar(
            select(AcademicTerm.id).where(
                AcademicTerm.organization_id == organization_id,
                AcademicTerm.school_id == school_id,
                AcademicTerm.academic_year_id == year_id,
                AcademicTerm.term_code == code,
            )
        )
        if dup is not None:
            raise Conflict("term_code already exists in this academic year.")
        term = AcademicTerm(
            organization_id=organization_id,
            school_id=school_id,
            academic_year_id=year_id,
            term_code=code,
            name=clean_name,
            display_order=display_order,
            starts_on=starts_on,
            ends_on=ends_on,
            status=ACTIVE,
            row_version=1,
        )
        session.add(term)
        session.flush()
        tenant_event(session, ctx, "academic.term.create", term, changes={"academic_year_id": year_id, "term_code": code})
        session.flush()
        session.refresh(term)
        return term


def update_term_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    school_id: int,
    year_id: int,
    term_id: int,
    *,
    expected_row_version: int,
    name: str | None = _UNCHANGED,
    display_order: int | None = _UNCHANGED,
    starts_on: date | None = _UNCHANGED,
    ends_on: date | None = _UNCHANGED,
    status: str | None = _UNCHANGED,
    correlation_id: str | None = None,
) -> AcademicTerm:
    ctx = _context(session, user_id, organization_id, "academic.term.update", correlation_id)
    if session.in_transaction():
        session.rollback()
    with service_transaction(session):
        _o, _s, _acc = _require_school(session, ctx, school_id, "academic_calendar.manage", lock_school=True)
        _acc.require_resource("academic_calendar.manage", school_id, "ACADEMIC_YEAR", year_id)  # R2 resource scope
        year = _require_year(session, organization_id, school_id, year_id, for_update=True)
        if year.status in (CLOSED, ARCHIVED):
            raise Conflict("Cannot modify terms of a closed or archived academic year.")
        term = session.scalar(
            select(AcademicTerm)
            .where(
                AcademicTerm.organization_id == organization_id,
                AcademicTerm.school_id == school_id,
                AcademicTerm.academic_year_id == year_id,
                AcademicTerm.id == term_id,
            )
            .with_for_update()
        )
        if term is None:
            raise NotFound("Academic term not found.")
        _check_version(term, expected_row_version, "AcademicTerm")
        before = {"name": term.name, "display_order": term.display_order, "starts_on": term.starts_on, "ends_on": term.ends_on, "status": term.status}
        if name is not _UNCHANGED:
            term.name = text_value(name, "name", 120)
        if display_order is not _UNCHANGED:
            term.display_order = display_order
        if starts_on is not _UNCHANGED:
            term.starts_on = date_value(starts_on, "starts_on")
        if ends_on is not _UNCHANGED:
            term.ends_on = date_value(ends_on, "ends_on")
        _validate_closed_interval(term.starts_on, term.ends_on, "academic_term")
        if term.starts_on < year.starts_on or term.ends_on > year.ends_on:
            raise InvalidInput("Term dates must fall within the academic year.")
        entry_oob = session.scalar(
            select(AcademicCalendarEntry.id).where(
                AcademicCalendarEntry.organization_id == organization_id,
                AcademicCalendarEntry.school_id == school_id,
                AcademicCalendarEntry.academic_year_id == year_id,
                AcademicCalendarEntry.academic_term_id == term.id,
                or_(
                    AcademicCalendarEntry.starts_on < term.starts_on,
                    AcademicCalendarEntry.ends_on > term.ends_on,
                ),
            )
        )
        if entry_oob is not None:
            raise Conflict("Existing calendar entries fall outside the updated term dates.")
        if status is not _UNCHANGED:
            if status not in UNIT_STATUSES:
                raise InvalidInput("status must be ACTIVE or INACTIVE.")
            term.status = status
        diff = _diff_changes(
            before,
            {"name": term.name, "display_order": term.display_order, "starts_on": term.starts_on, "ends_on": term.ends_on, "status": term.status},
        )
        if diff:
            tenant_event(session, ctx, "academic.term.update", term, changes=diff)
        session.flush()
        session.refresh(term)
        return term


def list_calendar_entries_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    school_id: int,
    year_id: int,
    *,
    correlation_id: str | None = None,
) -> list[AcademicCalendarEntry]:
    ctx = _context(session, user_id, organization_id, "academic.calendar.list", correlation_id)
    with session.begin():
        _o, _s, _acc = _require_school(session, ctx, school_id, "academic.view")
        _acc.require_resource("academic.view", school_id, "ACADEMIC_YEAR", year_id)  # R2 resource scope
        _require_year(session, organization_id, school_id, year_id)
        return list(
            session.scalars(
                select(AcademicCalendarEntry)
                .where(
                    AcademicCalendarEntry.organization_id == organization_id,
                    AcademicCalendarEntry.school_id == school_id,
                    AcademicCalendarEntry.academic_year_id == year_id,
                )
                .order_by(AcademicCalendarEntry.starts_on, AcademicCalendarEntry.id)
            ).all()
        )


def _in_abandoned_year():
    """Entries of a year archived straight from DRAFT, which never took effect."""
    return AcademicCalendarEntry.academic_year_id.in_(
        select(AcademicYear.id).where(AcademicYear.status == ARCHIVED, AcademicYear.activated_at.is_(None))
    )


def _refuse_stranding_year_patterns(session: Session, year: AcademicYear) -> None:
    """A year-specific working pattern must stay inside its year (F-13), also when the year moves."""
    from app.academics.extended_models import SchoolWorkingPattern

    patterns = session.scalars(
        select(SchoolWorkingPattern).where(
            SchoolWorkingPattern.organization_id == year.organization_id,
            SchoolWorkingPattern.school_id == year.school_id,
            SchoolWorkingPattern.academic_year_id == year.id,
            SchoolWorkingPattern.status.in_(("DRAFT", ACTIVE, "RETIRED")),
        )
    ).all()
    for p in patterns:
        outside = not year.starts_on <= p.effective_from <= year.ends_on
        # A retired pattern's end date is history and may lie past a year it was retired after.
        overruns = (
            p.status != "RETIRED"
            and p.effective_to is not None
            and p.effective_to > year.ends_on + timedelta(days=1)
        )
        if outside or overruns:
            raise Conflict("A working pattern of this year falls outside the updated academic year dates.")


def create_calendar_entry_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    school_id: int,
    year_id: int,
    *,
    title: str,
    entry_type: str,
    starts_on: date,
    ends_on: date,
    academic_term_id: int | None = None,
    entry_code: str | None = None,
    description: str | None = None,
    is_working_day: bool | None = None,
    correlation_id: str | None = None,
) -> AcademicCalendarEntry:
    ctx = _context(session, user_id, organization_id, "academic.calendar.create", correlation_id)
    if session.in_transaction():
        session.rollback()
    clean_title = text_value(title, "title", 160)
    if entry_type not in CALENDAR_ENTRY_TYPES:
        raise InvalidInput("Invalid entry_type.")
    _validate_closed_interval(starts_on, ends_on, "calendar_entry")
    clean_code = code_value(entry_code, "entry_code", 40) if entry_code else None
    clean_desc = text_value(description, "description", 500) if description else None

    with service_transaction(session):
        _o, _s, _acc = _require_school(session, ctx, school_id, "academic_calendar.manage", lock_school=True)
        _acc.require_resource("academic_calendar.manage", school_id, "ACADEMIC_YEAR", year_id)  # R2 resource scope
        year = _require_year(session, organization_id, school_id, year_id, for_update=True)
        if year.status in (CLOSED, ARCHIVED):
            raise Conflict("Cannot add calendar entries to a closed or archived academic year.")
        if starts_on < year.starts_on or ends_on > year.ends_on:
            raise InvalidInput("Calendar entry dates must fall within the academic year.")
        if academic_term_id is not None:
            term = session.scalar(
                select(AcademicTerm).where(
                    AcademicTerm.organization_id == organization_id,
                    AcademicTerm.school_id == school_id,
                    AcademicTerm.academic_year_id == year_id,
                    AcademicTerm.id == academic_term_id,
                ).with_for_update()
            )
            if term is None:
                raise NotFound("Academic term not found in this academic year.")
            if term.status != ACTIVE:
                raise InvalidInput("Inactive academic term cannot be assigned.")
            if starts_on < term.starts_on or ends_on > term.ends_on:
                raise InvalidInput("Calendar entry dates must fall within the selected academic term.")
        if is_working_day is not None:
            contradictory = session.scalar(
                select(AcademicCalendarEntry.id).where(
                    AcademicCalendarEntry.organization_id == organization_id,
                    AcademicCalendarEntry.school_id == school_id,
                    AcademicCalendarEntry.status == ACTIVE,
                    ~_in_abandoned_year(),
                    AcademicCalendarEntry.starts_on <= ends_on,
                    AcademicCalendarEntry.ends_on >= starts_on,
                    AcademicCalendarEntry.is_working_day.is_(not bool(is_working_day)),
                )
            )
            if contradictory is not None:
                raise Conflict("Overlapping active calendar entry has a contradictory is_working_day value.")
        entry = AcademicCalendarEntry(
            organization_id=organization_id,
            school_id=school_id,
            academic_year_id=year_id,
            academic_term_id=academic_term_id,
            entry_code=clean_code,
            title=clean_title,
            entry_type=entry_type,
            starts_on=starts_on,
            ends_on=ends_on,
            description=clean_desc,
            is_working_day=is_working_day,
            status=ACTIVE,
            row_version=1,
        )
        session.add(entry)
        session.flush()
        tenant_event(session, ctx, "academic.calendar.create", entry, changes={"academic_year_id": year_id, "title": clean_title, "entry_type": entry_type})
        session.flush()
        session.refresh(entry)
        return entry


def update_calendar_entry_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    school_id: int,
    year_id: int,
    entry_id: int,
    *,
    expected_row_version: int,
    title: str | None = _UNCHANGED,
    entry_type: str | None = _UNCHANGED,
    starts_on: date | None = _UNCHANGED,
    ends_on: date | None = _UNCHANGED,
    description: str | None = _UNCHANGED,
    is_working_day: bool | None = _UNCHANGED,
    status: str | None = _UNCHANGED,
    correlation_id: str | None = None,
) -> AcademicCalendarEntry:
    ctx = _context(session, user_id, organization_id, "academic.calendar.update", correlation_id)
    if session.in_transaction():
        session.rollback()
    with service_transaction(session):
        _o, _s, _acc = _require_school(session, ctx, school_id, "academic_calendar.manage", lock_school=True)
        _acc.require_resource("academic_calendar.manage", school_id, "ACADEMIC_YEAR", year_id)  # R2 resource scope
        year = _require_year(session, organization_id, school_id, year_id, for_update=True)
        if year.status in (CLOSED, ARCHIVED):
            raise Conflict("Cannot modify calendar entries of a closed or archived academic year.")
        entry = session.scalar(
            select(AcademicCalendarEntry)
            .where(
                AcademicCalendarEntry.organization_id == organization_id,
                AcademicCalendarEntry.school_id == school_id,
                AcademicCalendarEntry.academic_year_id == year_id,
                AcademicCalendarEntry.id == entry_id,
            )
            .with_for_update()
        )
        if entry is None:
            raise NotFound("Academic calendar entry not found.")
        _check_version(entry, expected_row_version, "AcademicCalendarEntry")
        before = {"title": entry.title, "entry_type": entry.entry_type, "starts_on": entry.starts_on, "ends_on": entry.ends_on, "status": entry.status, "description": entry.description, "is_working_day": entry.is_working_day}
        if title is not _UNCHANGED:
            entry.title = text_value(title, "title", 160)
        if entry_type is not _UNCHANGED:
            if entry_type not in CALENDAR_ENTRY_TYPES:
                raise InvalidInput("Invalid entry_type.")
            entry.entry_type = entry_type
        if starts_on is not _UNCHANGED:
            entry.starts_on = date_value(starts_on, "starts_on")
        if ends_on is not _UNCHANGED:
            entry.ends_on = date_value(ends_on, "ends_on")
        _validate_closed_interval(entry.starts_on, entry.ends_on, "calendar_entry")
        if entry.starts_on < year.starts_on or entry.ends_on > year.ends_on:
            raise InvalidInput("Calendar entry dates must fall within the academic year.")
        if entry.academic_term_id is not None:
            term = session.scalar(
                select(AcademicTerm).where(
                    AcademicTerm.organization_id == organization_id,
                    AcademicTerm.school_id == school_id,
                    AcademicTerm.academic_year_id == year_id,
                    AcademicTerm.id == entry.academic_term_id,
                ).with_for_update()
            )
            if term is not None and (entry.starts_on < term.starts_on or entry.ends_on > term.ends_on):
                raise InvalidInput("Calendar entry dates must fall within the selected academic term.")
        if description is not _UNCHANGED:
            entry.description = text_value(description, "description", 500) if description else None
        if is_working_day is not _UNCHANGED:
            entry.is_working_day = is_working_day
        if status is not _UNCHANGED:
            if status not in CALENDAR_ENTRY_STATUSES:
                raise InvalidInput("status must be ACTIVE or CANCELLED.")
            entry.status = status
        if entry.status == ACTIVE and entry.is_working_day is not None:
            contradictory = session.scalar(
                select(AcademicCalendarEntry.id).where(
                    AcademicCalendarEntry.organization_id == organization_id,
                    AcademicCalendarEntry.school_id == school_id,
                    AcademicCalendarEntry.id != entry.id,
                    AcademicCalendarEntry.status == ACTIVE,
                    ~_in_abandoned_year(),
                    AcademicCalendarEntry.starts_on <= entry.ends_on,
                    AcademicCalendarEntry.ends_on >= entry.starts_on,
                    AcademicCalendarEntry.is_working_day.is_(not bool(entry.is_working_day)),
                )
            )
            if contradictory is not None:
                raise Conflict("Overlapping active calendar entry has a contradictory is_working_day value.")
        diff = _diff_changes(
            before,
            {"title": entry.title, "entry_type": entry.entry_type, "starts_on": entry.starts_on, "ends_on": entry.ends_on, "status": entry.status, "description": entry.description, "is_working_day": entry.is_working_day},
        )
        if diff:
            tenant_event(session, ctx, "academic.calendar.update", entry, changes=diff)
        session.flush()
        session.refresh(entry)
        return entry


# ---------------------------------------------------------------------------
# SCH-017: Departments
# ---------------------------------------------------------------------------

def list_departments_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    school_id: int,
    *,
    correlation_id: str | None = None,
) -> list[AcademicDepartment]:
    ctx = _context(session, user_id, organization_id, "academic.department.list", correlation_id)
    with session.begin():
        _, _, access = _require_school(session, ctx, school_id, "academic.view")
        rows = list(
            session.scalars(
                select(AcademicDepartment)
                .where(
                    AcademicDepartment.organization_id == organization_id,
                    AcademicDepartment.school_id == school_id,
                )
                .order_by(AcademicDepartment.display_order, AcademicDepartment.id)
            ).all()
        )
        return [
            d
            for d in rows
            if access.allows_resource("academic.view", school_id, "DEPARTMENT", d.id)
        ]


def create_department_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    school_id: int,
    *,
    department_code: str,
    name: str,
    description: str | None = None,
    display_order: int = 1,
    correlation_id: str | None = None,
    in_transaction_ctx: AuthContext | None = None,
) -> AcademicDepartment:
    ctx = in_transaction_ctx or _context(session, user_id, organization_id, "academic.department.create", correlation_id)
    if in_transaction_ctx is None and session.in_transaction():
        session.rollback()
    code = code_value(department_code, "department_code", 40)
    clean_name = text_value(name, "name", 160)
    clean_desc = text_value(description, "description", 500) if description else None

    with _joined_or_owned_transaction(session, in_transaction_ctx is not None):
        _require_school(session, ctx, school_id, "academic.manage", lock_school=True)
        dup = session.scalar(
            select(AcademicDepartment.id).where(
                AcademicDepartment.organization_id == organization_id,
                AcademicDepartment.school_id == school_id,
                AcademicDepartment.department_code == code,
            )
        )
        if dup is not None:
            raise Conflict("department_code already exists for this School.")
        dept = AcademicDepartment(
            organization_id=organization_id,
            school_id=school_id,
            department_code=code,
            name=clean_name,
            description=clean_desc,
            display_order=display_order,
            status=ACTIVE,
            row_version=1,
        )
        session.add(dept)
        session.flush()
        tenant_event(session, ctx, "academic.department.create", dept, changes={"department_code": code, "name": clean_name})
        session.flush()
        session.refresh(dept)
        return dept


def update_department_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    school_id: int,
    department_id: int,
    *,
    expected_row_version: int,
    name: str | None = _UNCHANGED,
    description: str | None = _UNCHANGED,
    display_order: int | None = _UNCHANGED,
    status: str | None = _UNCHANGED,
    correlation_id: str | None = None,
) -> AcademicDepartment:
    ctx = _context(session, user_id, organization_id, "academic.department.update", correlation_id)
    if session.in_transaction():
        session.rollback()
    with service_transaction(session):
        _, _, access = _require_school(session, ctx, school_id, "academic.manage", lock_school=True)
        access.require_resource("academic.manage", school_id, "DEPARTMENT", department_id)
        dept = session.scalar(
            select(AcademicDepartment)
            .where(
                AcademicDepartment.organization_id == organization_id,
                AcademicDepartment.school_id == school_id,
                AcademicDepartment.id == department_id,
            )
            .with_for_update()
        )
        if dept is None:
            raise NotFound("Academic department not found.")
        _check_version(dept, expected_row_version, "AcademicDepartment")
        before = {"name": dept.name, "description": dept.description, "display_order": dept.display_order, "status": dept.status}
        if name is not _UNCHANGED:
            dept.name = text_value(name, "name", 160)
        if description is not _UNCHANGED:
            dept.description = text_value(description, "description", 500) if description else None
        if display_order is not _UNCHANGED:
            dept.display_order = display_order
        if status is not _UNCHANGED:
            if status not in UNIT_STATUSES:
                raise InvalidInput("status must be ACTIVE or INACTIVE.")
            dept.status = status
        diff = _diff_changes(
            before,
            {"name": dept.name, "description": dept.description, "display_order": dept.display_order, "status": dept.status},
        )
        if diff:
            tenant_event(session, ctx, "academic.department.update", dept, changes=diff)
        session.flush()
        session.refresh(dept)
        return dept


# ---------------------------------------------------------------------------
# SCH-012 / SCH-017 / SCH-018: Streams, Levels, Classes, Sections
# ---------------------------------------------------------------------------

def list_streams_for_user(
    session: Session, user_id: int, organization_id: int, school_id: int, config_id: int,
    *, correlation_id: str | None = None,
) -> list[AcademicStream]:
    ctx = _context(session, user_id, organization_id, "academic.stream.list", correlation_id)
    with session.begin():
        _o, _s, _acc = _require_school(session, ctx, school_id, "academic.view")
        _require_config(session, organization_id, school_id, config_id)
        _rows = list(
            session.scalars(
                select(AcademicStream)
                .where(
                    AcademicStream.organization_id == organization_id,
                    AcademicStream.school_id == school_id,
                    AcademicStream.config_id == config_id,
                )
                .order_by(AcademicStream.display_order, AcademicStream.id)
            ).all()
        )
        _hidden = _acc.resource_denied_ids("academic.view", "DEPARTMENT", school_id)  # R2
        return [r for r in _rows if r.department_id not in _hidden]


def create_stream_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    school_id: int,
    config_id: int,
    *,
    stream_code: str,
    name: str,
    department_id: int | None = None,
    display_order: int = 1,
    correlation_id: str | None = None,
    in_transaction_ctx: AuthContext | None = None,
) -> AcademicStream:
    ctx = in_transaction_ctx or _context(session, user_id, organization_id, "academic.stream.create", correlation_id)
    if in_transaction_ctx is None and session.in_transaction():
        session.rollback()
    code = code_value(stream_code, "stream_code", 40)
    clean_name = text_value(name, "name", 160)
    with _joined_or_owned_transaction(session, in_transaction_ctx is not None):
        _o, _s, _acc = _require_school(session, ctx, school_id, "academic.manage", lock_school=True)
        cfg = _require_config(session, organization_id, school_id, config_id, for_update=True)
        _assert_config_mutable(cfg, structural=True)
        dept_snap: str | None = None
        if department_id is not None:
            _acc.require_resource("academic.manage", school_id, "DEPARTMENT", department_id)  # R2
            dept_snap = _require_active_department(session, organization_id, school_id, department_id).name
        if session.scalar(
            select(AcademicStream.id).where(
                AcademicStream.organization_id == organization_id,
                AcademicStream.school_id == school_id,
                AcademicStream.config_id == config_id,
                AcademicStream.stream_code == code,
            )
        ) is not None:
            raise Conflict("stream_code already exists in this configuration.")
        stream = AcademicStream(
            organization_id=organization_id,
            school_id=school_id,
            config_id=config_id,
            department_id=department_id,
            department_name_snapshot=dept_snap,
            stream_code=code,
            name=clean_name,
            display_order=display_order,
            status=ACTIVE,
            row_version=1,
        )
        session.add(stream)
        session.flush()
        tenant_event(session, ctx, "academic.stream.create", stream, changes={"config_id": config_id, "stream_code": code})
        session.flush()
        session.refresh(stream)
        return stream


def update_stream_for_user(
    session: Session, user_id: int, organization_id: int, school_id: int, config_id: int, stream_id: int,
    *, expected_row_version: int, name: str | None = _UNCHANGED, department_id: int | None = _UNCHANGED,
    display_order: int | None = _UNCHANGED, status: str | None = _UNCHANGED, correlation_id: str | None = None,
) -> AcademicStream:
    ctx = _context(session, user_id, organization_id, "academic.stream.update", correlation_id)
    if session.in_transaction():
        session.rollback()
    with service_transaction(session):
        _o, _s, _acc = _require_school(session, ctx, school_id, "academic.manage", lock_school=True)
        cfg = _require_config(session, organization_id, school_id, config_id, for_update=True)
        _assert_config_mutable(cfg, structural=True)
        lineage = lineage_problems(session, cfg)
        stream = session.scalar(
            select(AcademicStream).where(
                AcademicStream.organization_id == organization_id,
                AcademicStream.school_id == school_id,
                AcademicStream.config_id == config_id,
                AcademicStream.id == stream_id,
            ).with_for_update()
        )
        if stream is None:
            raise NotFound("Academic stream not found.")
        if stream.department_id is not None:
            _acc.require_resource("academic.manage", school_id, "DEPARTMENT", stream.department_id)  # R2
        _check_version(stream, expected_row_version, "AcademicStream")
        before = {"name": stream.name, "department_id": stream.department_id, "display_order": stream.display_order, "status": stream.status}
        if name is not _UNCHANGED:
            stream.name = text_value(name, "name", 160)
        if department_id is not _UNCHANGED:
            if department_id is not None:
                _acc.require_resource("academic.manage", school_id, "DEPARTMENT", department_id)  # R2
                dept = _require_active_department(session, organization_id, school_id, department_id)
                stream.department_name_snapshot = dept.name
            else:
                stream.department_name_snapshot = None
            stream.department_id = department_id
        if display_order is not _UNCHANGED:
            stream.display_order = display_order
        if status is not _UNCHANGED:
            if status not in UNIT_STATUSES:
                raise InvalidInput("status must be ACTIVE or INACTIVE.")
            stream.status = status
        diff = _diff_changes(before, {"name": stream.name, "department_id": stream.department_id, "display_order": stream.display_order, "status": stream.status})
        if diff:
            tenant_event(session, ctx, "academic.stream.update", stream, changes=diff)
        session.flush()
        session.refresh(stream)
        require_no_new_problems(session, cfg, lineage)
        return stream


def list_levels_for_user(
    session: Session, user_id: int, organization_id: int, school_id: int, config_id: int,
    *, as_of: date | None = None, correlation_id: str | None = None) -> list[AcademicLevel]:
    ctx = _context(session, user_id, organization_id, "academic.level.list", correlation_id)
    with session.begin():
        _require_school(session, ctx, school_id, "academic.view")
        _require_config(session, organization_id, school_id, config_id)
        q = select(AcademicLevel).where(
            AcademicLevel.organization_id == organization_id,
            AcademicLevel.school_id == school_id,
            AcademicLevel.config_id == config_id,
        )
        if as_of is not None:
            q = q.where(*_as_of_clause(AcademicLevel, as_of))
        return list(session.scalars(q.order_by(AcademicLevel.display_order, AcademicLevel.id)).all())


def create_level_for_user(
    session: Session, user_id: int, organization_id: int, school_id: int, config_id: int,
    *, level_code: str, name: str, parent_level_id: int | None = None, display_order: int = 1,
    effective_from: date | None = None, effective_to: date | None = None, correlation_id: str | None = None,
    in_transaction_ctx: AuthContext | None = None,
) -> AcademicLevel:
    ctx = in_transaction_ctx or _context(session, user_id, organization_id, "academic.level.create", correlation_id)
    if in_transaction_ctx is None and session.in_transaction():
        session.rollback()
    code = code_value(level_code, "level_code", 40)
    clean_name = text_value(name, "name", 160)
    _validate_half_open(effective_from, effective_to)
    with _joined_or_owned_transaction(session, in_transaction_ctx is not None):
        _require_school(session, ctx, school_id, "academic.manage", lock_school=True)
        cfg = _require_config(session, organization_id, school_id, config_id, for_update=True)
        _assert_config_mutable(cfg, structural=True)
        if parent_level_id is not None:
            _ensure_no_level_cycle(session, organization_id, school_id, config_id, None, parent_level_id)
        if session.scalar(
            select(AcademicLevel.id).where(
                AcademicLevel.organization_id == organization_id,
                AcademicLevel.school_id == school_id,
                AcademicLevel.config_id == config_id,
                AcademicLevel.level_code == code,
            )
        ) is not None:
            raise Conflict("level_code already exists in this configuration.")
        level = AcademicLevel(
            organization_id=organization_id, school_id=school_id, config_id=config_id,
            parent_level_id=parent_level_id, level_code=code, name=clean_name,
            display_order=display_order, effective_from=effective_from, effective_to=effective_to,
            status=ACTIVE, row_version=1,
        )
        session.add(level)
        session.flush()
        tenant_event(session, ctx, "academic.level.create", level, changes={"config_id": config_id, "level_code": code})
        session.flush()
        session.refresh(level)
        return level


def update_level_for_user(
    session: Session, user_id: int, organization_id: int, school_id: int, config_id: int, level_id: int,
    *, expected_row_version: int, name: str | None = _UNCHANGED, parent_level_id: int | None = _UNCHANGED,
    display_order: int | None = _UNCHANGED, effective_from: date | None = _UNCHANGED,
    effective_to: date | None = _UNCHANGED, status: str | None = _UNCHANGED, correlation_id: str | None = None) -> AcademicLevel:
    ctx = _context(session, user_id, organization_id, "academic.level.update", correlation_id)
    if session.in_transaction():
        session.rollback()
    with service_transaction(session):
        _require_school(session, ctx, school_id, "academic.manage", lock_school=True)
        cfg = _require_config(session, organization_id, school_id, config_id, for_update=True)
        _assert_config_mutable(cfg, structural=True)
        lineage = lineage_problems(session, cfg)
        level = session.scalar(
            select(AcademicLevel).where(
                AcademicLevel.organization_id == organization_id,
                AcademicLevel.school_id == school_id,
                AcademicLevel.config_id == config_id,
                AcademicLevel.id == level_id,
            ).with_for_update()
        )
        if level is None:
            raise NotFound("Academic level not found.")
        _check_version(level, expected_row_version, "AcademicLevel")
        before = {"name": level.name, "parent_level_id": level.parent_level_id, "display_order": level.display_order, "status": level.status, "effective_from": level.effective_from, "effective_to": level.effective_to}
        if name is not _UNCHANGED:
            level.name = text_value(name, "name", 160)
        if parent_level_id is not _UNCHANGED:
            if parent_level_id is not None:
                _ensure_no_level_cycle(session, organization_id, school_id, config_id, level.id, parent_level_id)
            level.parent_level_id = parent_level_id
        if display_order is not _UNCHANGED:
            level.display_order = display_order
        if effective_from is not _UNCHANGED:
            level.effective_from = date_value(effective_from, "effective_from") if effective_from is not None else None
        if effective_to is not _UNCHANGED:
            level.effective_to = date_value(effective_to, "effective_to") if effective_to is not None else None
        _validate_half_open(level.effective_from, level.effective_to)
        if status is not _UNCHANGED:
            if status not in UNIT_STATUSES:
                raise InvalidInput("status must be ACTIVE or INACTIVE.")
            level.status = status
        diff = _diff_changes(before, {"name": level.name, "parent_level_id": level.parent_level_id, "display_order": level.display_order, "status": level.status, "effective_from": level.effective_from, "effective_to": level.effective_to})
        if diff:
            tenant_event(session, ctx, "academic.level.update", level, changes=diff)
        session.flush()
        session.refresh(level)
        require_no_new_problems(session, cfg, lineage)
        return level


def list_classes_for_user(
    session: Session, user_id: int, organization_id: int, school_id: int, config_id: int,
    *, as_of: date | None = None, correlation_id: str | None = None) -> list[AcademicClass]:
    ctx = _context(session, user_id, organization_id, "academic.class.list", correlation_id)
    with session.begin():
        _o, _s, _acc = _require_school(session, ctx, school_id, "academic.view")
        _require_config(session, organization_id, school_id, config_id)
        q = select(AcademicClass).where(
            AcademicClass.organization_id == organization_id,
            AcademicClass.school_id == school_id,
            AcademicClass.config_id == config_id,
        )
        if as_of is not None:
            q = q.where(*_as_of_clause(AcademicClass, as_of))
        _hidden = _acc.resource_denied_ids("academic.view", "DEPARTMENT", school_id)  # R2
        return [
            r
            for r in session.scalars(q.order_by(AcademicClass.display_order, AcademicClass.id)).all()
            if r.department_id not in _hidden
        ]


def create_class_for_user(
    session: Session, user_id: int, organization_id: int, school_id: int, config_id: int,
    *, class_code: str, name: str, level_id: int | None = None, department_id: int | None = None,
    display_order: int = 1, allows_streams: bool = False, effective_from: date | None = None,
    effective_to: date | None = None, correlation_id: str | None = None,
    in_transaction_ctx: AuthContext | None = None,
) -> AcademicClass:
    ctx = in_transaction_ctx or _context(session, user_id, organization_id, "academic.class.create", correlation_id)
    if in_transaction_ctx is None and session.in_transaction():
        session.rollback()
    code = code_value(class_code, "class_code", 40)
    clean_name = text_value(name, "name", 160)
    _validate_half_open(effective_from, effective_to)
    with _joined_or_owned_transaction(session, in_transaction_ctx is not None):
        _o, _s, _acc = _require_school(session, ctx, school_id, "academic.manage", lock_school=True)
        cfg = _require_config(session, organization_id, school_id, config_id, for_update=True)
        _assert_config_mutable(cfg, structural=True)
        if level_id is not None:
            lv = session.scalar(
                select(AcademicLevel).where(
                    AcademicLevel.organization_id == organization_id,
                    AcademicLevel.school_id == school_id,
                    AcademicLevel.config_id == config_id,
                    AcademicLevel.id == level_id,
                )
            )
            if lv is None:
                raise NotFound("Academic level not found in this configuration.")
            if lv.status != ACTIVE:
                raise InvalidInput("Inactive academic level cannot be assigned.")
        dept_snap: str | None = None
        if department_id is not None:
            _acc.require_resource("academic.manage", school_id, "DEPARTMENT", department_id)  # R2
            dept_snap = _require_active_department(session, organization_id, school_id, department_id).name
        if session.scalar(
            select(AcademicClass.id).where(
                AcademicClass.organization_id == organization_id,
                AcademicClass.school_id == school_id,
                AcademicClass.config_id == config_id,
                AcademicClass.class_code == code,
            )
        ) is not None:
            raise Conflict("class_code already exists in this configuration.")
        cls = AcademicClass(
            organization_id=organization_id, school_id=school_id, config_id=config_id,
            level_id=level_id, department_id=department_id, department_name_snapshot=dept_snap, class_code=code, name=clean_name,
            display_order=display_order, allows_streams=allows_streams,
            effective_from=effective_from, effective_to=effective_to, status=ACTIVE, row_version=1,
        )
        session.add(cls)
        session.flush()
        tenant_event(session, ctx, "academic.class.create", cls, changes={"config_id": config_id, "class_code": code})
        session.flush()
        session.refresh(cls)
        return cls


def update_class_for_user(
    session: Session, user_id: int, organization_id: int, school_id: int, config_id: int, class_id: int,
    *, expected_row_version: int, name: str | None = _UNCHANGED, level_id: int | None = _UNCHANGED,
    department_id: int | None = _UNCHANGED, display_order: int | None = _UNCHANGED,
    allows_streams: bool | None = _UNCHANGED, effective_from: date | None = _UNCHANGED,
    effective_to: date | None = _UNCHANGED, status: str | None = _UNCHANGED, correlation_id: str | None = None) -> AcademicClass:
    ctx = _context(session, user_id, organization_id, "academic.class.update", correlation_id)
    if session.in_transaction():
        session.rollback()
    with service_transaction(session):
        org, school, _acc = _require_school(session, ctx, school_id, "academic.manage", lock_school=True)
        cfg = _require_config(session, organization_id, school_id, config_id, for_update=True)
        _assert_config_mutable(cfg, structural=True)
        lineage = lineage_problems(session, cfg)
        cls = session.scalar(
            select(AcademicClass).where(
                AcademicClass.organization_id == organization_id,
                AcademicClass.school_id == school_id,
                AcademicClass.config_id == config_id,
                AcademicClass.id == class_id,
            ).with_for_update()
        )
        if cls is None:
            raise NotFound("Academic class not found.")
        if cls.department_id is not None:
            _acc.require_resource("academic.manage", school_id, "DEPARTMENT", cls.department_id)  # R2
        _check_version(cls, expected_row_version, "AcademicClass")
        before = {"name": cls.name, "level_id": cls.level_id, "department_id": cls.department_id, "allows_streams": cls.allows_streams, "status": cls.status, "display_order": cls.display_order, "effective_from": cls.effective_from, "effective_to": cls.effective_to}
        if name is not _UNCHANGED:
            cls.name = text_value(name, "name", 160)
        if level_id is not _UNCHANGED:
            if level_id is not None:
                lv = session.scalar(
                    select(AcademicLevel).where(
                        AcademicLevel.organization_id == organization_id,
                        AcademicLevel.school_id == school_id,
                        AcademicLevel.config_id == config_id,
                        AcademicLevel.id == level_id,
                    )
                )
                if lv is None:
                    raise NotFound("Academic level not found in this configuration.")
                if lv.status != ACTIVE:
                    raise InvalidInput("Inactive academic level cannot be assigned.")
            cls.level_id = level_id
        if department_id is not _UNCHANGED:
            if department_id is not None:
                _acc.require_resource("academic.manage", school_id, "DEPARTMENT", department_id)  # R2
                dept = _require_active_department(session, organization_id, school_id, department_id)
                cls.department_name_snapshot = dept.name
            else:
                cls.department_name_snapshot = None
            cls.department_id = department_id
        if display_order is not _UNCHANGED:
            cls.display_order = display_order
        if allows_streams is not _UNCHANGED:
            if not allows_streams and session.scalar(
                select(AcademicSection.id).where(
                    AcademicSection.organization_id == organization_id,
                    AcademicSection.school_id == school_id,
                    AcademicSection.config_id == config_id,
                    AcademicSection.class_id == cls.id,
                    AcademicSection.stream_id.is_not(None),
                )
            ) is not None:
                raise Conflict("Cannot disable allows_streams while sections reference a stream.")
            if not allows_streams and cls.allows_streams:
                _assert_no_live_stream_rules(session, cls, _school_today(org, school))
            cls.allows_streams = bool(allows_streams)
        if effective_from is not _UNCHANGED:
            cls.effective_from = date_value(effective_from, "effective_from") if effective_from is not None else None
        if effective_to is not _UNCHANGED:
            cls.effective_to = date_value(effective_to, "effective_to") if effective_to is not None else None
        _validate_half_open(cls.effective_from, cls.effective_to)
        if status is not _UNCHANGED:
            if status not in UNIT_STATUSES:
                raise InvalidInput("status must be ACTIVE or INACTIVE.")
            cls.status = status
        diff = _diff_changes(before, {"name": cls.name, "level_id": cls.level_id, "department_id": cls.department_id, "allows_streams": cls.allows_streams, "status": cls.status, "display_order": cls.display_order, "effective_from": cls.effective_from, "effective_to": cls.effective_to})
        if diff:
            tenant_event(session, ctx, "academic.class.update", cls, changes=diff)
        session.flush()
        session.refresh(cls)
        require_no_new_problems(session, cfg, lineage)
        return cls


def list_sections_for_user(
    session: Session, user_id: int, organization_id: int, school_id: int, config_id: int,
    *, class_id: int | None = None, as_of: date | None = None, correlation_id: str | None = None) -> list[AcademicSection]:
    ctx = _context(session, user_id, organization_id, "academic.section.list", correlation_id)
    with session.begin():
        _o, _s, _acc = _require_school(session, ctx, school_id, "academic.view")
        _require_config(session, organization_id, school_id, config_id)
        q = select(AcademicSection).where(
            AcademicSection.organization_id == organization_id,
            AcademicSection.school_id == school_id,
            AcademicSection.config_id == config_id,
        )
        if class_id is not None:
            q = q.where(AcademicSection.class_id == class_id)
        if as_of is not None:
            q = q.where(*_as_of_clause(AcademicSection, as_of))
        _hidden = _acc.resource_denied_ids("academic.view", "DEPARTMENT", school_id)  # R2
        _rows = list(session.scalars(q.order_by(AcademicSection.class_id, AcademicSection.display_order, AcademicSection.id)).all())
        if _hidden:
            _blocked = set(
                session.scalars(
                    select(AcademicClass.id).where(
                        AcademicClass.organization_id == organization_id,
                        AcademicClass.school_id == school_id,
                        AcademicClass.department_id.in_(_hidden),
                    )
                ).all()
            )
            _rows = [r for r in _rows if r.class_id not in _blocked]
        return _rows


def create_section_for_user(
    session: Session, user_id: int, organization_id: int, school_id: int, config_id: int,
    *, class_id: int, section_code: str, name: str, stream_id: int | None = None,
    display_order: int = 1, capacity: int | None = None, effective_from: date | None = None,
    effective_to: date | None = None, correlation_id: str | None = None,
    in_transaction_ctx: AuthContext | None = None,
) -> AcademicSection:
    ctx = in_transaction_ctx or _context(session, user_id, organization_id, "academic.section.create", correlation_id)
    if in_transaction_ctx is None and session.in_transaction():
        session.rollback()
    code = code_value(section_code, "section_code", 40)
    clean_name = text_value(name, "name", 160)
    _validate_half_open(effective_from, effective_to)
    if capacity is not None and capacity < 1:
        raise InvalidInput("capacity must be at least 1.")
    with _joined_or_owned_transaction(session, in_transaction_ctx is not None):
        _o, _s, _acc = _require_school(session, ctx, school_id, "academic.manage", lock_school=True)
        cfg = _require_config(session, organization_id, school_id, config_id, for_update=True)
        _assert_config_mutable(cfg, structural=True)
        cls = session.scalar(
            select(AcademicClass).where(
                AcademicClass.organization_id == organization_id,
                AcademicClass.school_id == school_id,
                AcademicClass.config_id == config_id,
                AcademicClass.id == class_id,
            )
        )
        if cls is None:
            raise NotFound("Academic class not found in this configuration.")
        if cls.department_id is not None:
            _acc.require_resource("academic.manage", school_id, "DEPARTMENT", cls.department_id)  # R2
        if cls.status != ACTIVE:
            raise InvalidInput("Inactive academic class cannot receive new sections.")
        if stream_id is not None:
            if not cls.allows_streams:
                raise InvalidInput("Selected academic class does not allow streams.")
            st = session.scalar(
                select(AcademicStream).where(
                    AcademicStream.organization_id == organization_id,
                    AcademicStream.school_id == school_id,
                    AcademicStream.config_id == config_id,
                    AcademicStream.id == stream_id,
                )
            )
            if st is None:
                raise NotFound("Academic stream not found in this configuration.")
            if st.status != ACTIVE:
                raise InvalidInput("Inactive academic stream cannot be assigned.")
        if session.scalar(
            select(AcademicSection.id).where(
                AcademicSection.organization_id == organization_id,
                AcademicSection.school_id == school_id,
                AcademicSection.config_id == config_id,
                AcademicSection.class_id == class_id,
                AcademicSection.section_code == code,
            )
        ) is not None:
            raise Conflict("section_code already exists in this class.")
        section = AcademicSection(
            organization_id=organization_id, school_id=school_id, config_id=config_id,
            class_id=class_id, stream_id=stream_id, section_code=code, name=clean_name,
            display_order=display_order, capacity=capacity,
            effective_from=effective_from, effective_to=effective_to, status=ACTIVE, row_version=1,
        )
        session.add(section)
        session.flush()
        tenant_event(session, ctx, "academic.section.create", section, changes={"config_id": config_id, "class_id": class_id, "section_code": code})
        session.flush()
        session.refresh(section)
        return section


def update_section_for_user(
    session: Session, user_id: int, organization_id: int, school_id: int, config_id: int, section_id: int,
    *, expected_row_version: int, name: str | None = _UNCHANGED, stream_id: int | None = _UNCHANGED,
    display_order: int | None = _UNCHANGED, capacity: int | None = _UNCHANGED,
    effective_from: date | None = _UNCHANGED, effective_to: date | None = _UNCHANGED,
    status: str | None = _UNCHANGED, correlation_id: str | None = None) -> AcademicSection:
    ctx = _context(session, user_id, organization_id, "academic.section.update", correlation_id)
    if session.in_transaction():
        session.rollback()
    with service_transaction(session):
        _o, _s, _acc = _require_school(session, ctx, school_id, "academic.manage", lock_school=True)
        cfg = _require_config(session, organization_id, school_id, config_id, for_update=True)
        _assert_config_mutable(cfg, structural=True)
        lineage = lineage_problems(session, cfg)
        section = session.scalar(
            select(AcademicSection).where(
                AcademicSection.organization_id == organization_id,
                AcademicSection.school_id == school_id,
                AcademicSection.config_id == config_id,
                AcademicSection.id == section_id,
            ).with_for_update()
        )
        if section is None:
            raise NotFound("Academic section not found.")
        _sec_dept = session.scalar(
            select(AcademicClass.department_id).where(
                AcademicClass.organization_id == organization_id,
                AcademicClass.school_id == school_id,
                AcademicClass.id == section.class_id,
            )
        )
        if _sec_dept is not None:
            _acc.require_resource("academic.manage", school_id, "DEPARTMENT", _sec_dept)  # R2
        _check_version(section, expected_row_version, "AcademicSection")
        before = {"name": section.name, "stream_id": section.stream_id, "capacity": section.capacity, "status": section.status, "display_order": section.display_order, "effective_from": section.effective_from, "effective_to": section.effective_to}
        if name is not _UNCHANGED:
            section.name = text_value(name, "name", 160)
        if stream_id is not _UNCHANGED:
            if stream_id is not None:
                cls = session.get(AcademicClass, section.class_id)
                if cls is not None and not cls.allows_streams:
                    raise InvalidInput("Selected academic class does not allow streams.")
                st = session.scalar(
                    select(AcademicStream).where(
                        AcademicStream.organization_id == organization_id,
                        AcademicStream.school_id == school_id,
                        AcademicStream.config_id == config_id,
                        AcademicStream.id == stream_id,
                    )
                )
                if st is None:
                    raise NotFound("Academic stream not found in this configuration.")
                if st.status != ACTIVE:
                    raise InvalidInput("Inactive academic stream cannot be assigned.")
            section.stream_id = stream_id
        if display_order is not _UNCHANGED:
            section.display_order = display_order
        if capacity is not _UNCHANGED:
            if capacity is not None and capacity < 1:
                raise InvalidInput("capacity must be at least 1.")
            section.capacity = capacity
        if effective_from is not _UNCHANGED:
            section.effective_from = date_value(effective_from, "effective_from") if effective_from is not None else None
        if effective_to is not _UNCHANGED:
            section.effective_to = date_value(effective_to, "effective_to") if effective_to is not None else None
        _validate_half_open(section.effective_from, section.effective_to)
        if status is not _UNCHANGED:
            if status not in UNIT_STATUSES:
                raise InvalidInput("status must be ACTIVE or INACTIVE.")
            section.status = status
        diff = _diff_changes(before, {"name": section.name, "stream_id": section.stream_id, "capacity": section.capacity, "status": section.status, "display_order": section.display_order, "effective_from": section.effective_from, "effective_to": section.effective_to})
        if diff:
            tenant_event(session, ctx, "academic.section.update", section, changes=diff)
        session.flush()
        session.refresh(section)
        require_no_new_problems(session, cfg, lineage)
        return section


# ── SCH-013: Class Progression & Promotion Rules ────────────────────────────────────────────


def _school_today(org: Organization, school: School) -> date:
    return datetime.now(ZoneInfo(school.timezone or org.timezone or "Asia/Kolkata")).date()


def _assert_progression_config(cfg: SchoolAcademicConfig, effective_from: date, today: date) -> None:
    """F-43: a history-locked configuration is in use; its effective progression history may not be
    rewritten, so rules there may only take effect from today onward."""
    if cfg.status == ARCHIVED:
        raise Conflict("Cannot use progression rules on an ARCHIVED academic configuration.")
    if cfg.is_locked_for_history and effective_from < today:
        raise Conflict(
            "This academic configuration is locked for history; progression rules may not be backdated."
        )


def _progression_overlap(a_from: date, a_to: date | None, b_from: date, b_to: date | None) -> bool:
    if a_to is not None and a_to <= b_from:
        return False
    if b_to is not None and b_to <= a_from:
        return False
    return True


# RISK-SF-008: integrity between rules. Callers hold the School row lock, and read the peers with a
# locking (current) read, so concurrent creations and activations cannot both pass.

def _progression_peers(
    session: Session, organization_id: int, school_id: int, config_id: int, statuses: tuple[str, ...]
) -> list[AcademicProgressionRule]:
    return list(
        session.scalars(
            select(AcademicProgressionRule)
            .where(
                AcademicProgressionRule.organization_id == organization_id,
                AcademicProgressionRule.school_id == school_id,
                AcademicProgressionRule.config_id == config_id,
                AcademicProgressionRule.status.in_(statuses),
            )
            .with_for_update()
        ).all()
    )


def _assert_no_live_stream_rules(session: Session, cls: AcademicClass, today: date) -> None:
    """DEC-PROG-002: drafts and rules still in effect or to come keep a class's streams in use.

    Ended, retired and cancelled rules are history and are left as they are.
    """
    rule = AcademicProgressionRule
    names = session.scalars(
        select(rule.rule_name)
        .where(
            rule.organization_id == cls.organization_id,
            rule.school_id == cls.school_id,
            rule.config_id == cls.config_id,
            or_(
                and_(rule.source_class_id == cls.id, rule.source_stream_id.is_not(None)),
                and_(rule.target_class_id == cls.id, rule.target_stream_id.is_not(None)),
            ),
            or_(
                rule.status == DRAFT,
                and_(rule.status.in_((ACTIVE, "RETIRED")), or_(rule.effective_to.is_(None), rule.effective_to > today)),
            ),
        )
        .order_by(rule.id)
        .with_for_update()
    ).all()
    if names:
        listed = ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")
        raise Conflict(
            f"Cannot disable allows_streams while progression rules use this class's streams: {listed}. "
            "Retire or cancel them first."
        )


def _assert_not_duplicate(rule: AcademicProgressionRule, peers: list[AcademicProgressionRule]) -> None:
    """Name, default flag and approval mark do not make a different transition; criteria do."""

    def key(r: AcademicProgressionRule) -> tuple:
        return (r.source_class_id, r.source_stream_id, r.outcome_type, r.target_class_id, r.target_stream_id, r.criteria_json or None)

    for peer in peers:
        if peer.id != rule.id and key(peer) == key(rule) and _progression_overlap(
            peer.effective_from, peer.effective_to, rule.effective_from, rule.effective_to
        ):
            raise Conflict("An identical progression rule already exists for an overlapping period.")


def _closes_progression_cycle(
    rule: AcademicProgressionRule, peers: list[AcademicProgressionRule], stream_classes: set[int]
) -> bool:
    """Would ``rule`` complete a chain, live on one date, that leads back to itself through a class change?

    Retention and graduation are not transitions. A stream change within one class is not progression by
    itself. DEC-PROG-001: a rule with no destination stream may be followed by a rule for any stream of
    its destination class, when that class allows streams. No stream is assigned to anyone.
    """
    transitions = ("PROMOTE", "ALTERNATIVE_PATHWAY")
    if rule.outcome_type not in transitions:
        return False

    def follows(a: AcademicProgressionRule, b: AcademicProgressionRule) -> bool:
        if a.target_class_id != b.source_class_id:
            return False
        if b.source_stream_id in (None, a.target_stream_id):
            return True
        return a.target_stream_id is None and a.target_class_id in stream_classes

    def moves(r: AcademicProgressionRule) -> bool:
        return r.target_class_id != r.source_class_id

    others = [p for p in peers if p.id != rule.id and p.outcome_type in transitions]
    # The set of live rules only grows on a start date, so those dates are enough to examine.
    dates = {rule.effective_from} | {
        p.effective_from
        for p in others
        if p.effective_from > rule.effective_from and (rule.effective_to is None or p.effective_from < rule.effective_to)
    }
    for day in dates:
        live = [rule] + [p for p in others if p.effective_from <= day and (p.effective_to is None or day < p.effective_to)]
        stack = [(rule, moves(rule))]
        seen: set[tuple[int, bool]] = set()
        while stack:
            current, moved = stack.pop()
            for nxt in live:
                if not follows(current, nxt):
                    continue
                if nxt is rule:
                    if moved:
                        return True
                    continue
                state = (nxt.id, moved or moves(nxt))
                if state not in seen:
                    seen.add(state)
                    stack.append((nxt, state[1]))
    return False


def list_progression_rules_for_user(
    session: Session,
    *,
    user_id: int,
    organization_id: int,
    school_id: int,
    config_id: int | None = None,
    source_class_id: int | None = None,
    status: str | None = None,
    correlation_id: str | None = None,
) -> list[AcademicProgressionRule]:
    ctx = _context(session, user_id, organization_id, "academic.view", correlation_id)
    _require_school(session, ctx, school_id, "academic.view")
    stmt = select(AcademicProgressionRule).where(
        AcademicProgressionRule.organization_id == organization_id,
        AcademicProgressionRule.school_id == school_id,
    )
    if config_id is not None:
        stmt = stmt.where(AcademicProgressionRule.config_id == config_id)
    if source_class_id is not None:
        stmt = stmt.where(AcademicProgressionRule.source_class_id == source_class_id)
    if status is not None:
        clean_status = status.strip().upper()
        if clean_status not in PROGRESSION_STATUSES:
            raise InvalidInput("Invalid progression rule status.")
        stmt = stmt.where(AcademicProgressionRule.status == clean_status)
    return list(
        session.scalars(
            stmt.order_by(AcademicProgressionRule.source_class_id, AcademicProgressionRule.id.desc())
        ).all()
    )


def create_progression_rule_for_user(
    session: Session,
    *,
    user_id: int,
    organization_id: int,
    school_id: int,
    config_id: int,
    rule_name: str,
    source_class_id: int,
    outcome_type: str,
    target_class_id: int | None = None,
    source_stream_id: int | None = None,
    target_stream_id: int | None = None,
    is_default: bool = True,
    requires_approval: bool = False,
    criteria_json: dict[str, Any] | None = None,
    effective_from: date,
    effective_to: date | None = None,
    correlation_id: str | None = None,
) -> AcademicProgressionRule:
    ctx = _context(session, user_id, organization_id, "academic_progression.manage", correlation_id)
    clean_name = text_value(rule_name, "rule_name", 160)
    clean_outcome = outcome_type.strip().upper()
    if clean_outcome not in PROGRESSION_OUTCOMES:
        raise InvalidInput("outcome_type must be PROMOTE, GRADUATE, RETAIN, or ALTERNATIVE_PATHWAY.")
    _validate_half_open(effective_from, effective_to, required_from=True)
    if clean_outcome == "GRADUATE":
        if target_class_id is not None:
            raise InvalidInput("GRADUATE progression rules must not specify target_class_id.")
        if target_stream_id is not None:
            raise InvalidInput("GRADUATE progression rules must not specify target_stream_id.")
    else:
        if target_class_id is None:
            raise InvalidInput(f"{clean_outcome} progression rules require target_class_id.")
        if clean_outcome == "PROMOTE" and target_class_id == source_class_id:
            raise InvalidInput("PROMOTE progression rule target_class_id must differ from source_class_id.")
        if clean_outcome == "RETAIN" and target_class_id != source_class_id:
            raise InvalidInput("RETAIN progression rule target_class_id must equal source_class_id.")

    with service_transaction(session):
        org, school, _ = _require_school(session, ctx, school_id, "academic_progression.manage", lock_school=True)
        cfg = session.scalar(
            select(SchoolAcademicConfig).where(
                SchoolAcademicConfig.organization_id == organization_id,
                SchoolAcademicConfig.school_id == school_id,
                SchoolAcademicConfig.id == config_id,
            )
        )
        if cfg is None:
            raise NotFound("Academic configuration not found.")
        _assert_progression_config(cfg, effective_from, _school_today(org, school))

        src_cls = session.scalar(
            select(AcademicClass).where(
                AcademicClass.organization_id == organization_id,
                AcademicClass.school_id == school_id,
                AcademicClass.config_id == config_id,
                AcademicClass.id == source_class_id,
            )
        )
        if src_cls is None:
            raise NotFound("Source academic class not found in this configuration.")
        if src_cls.status != ACTIVE:
            raise InvalidInput("Inactive source academic class cannot be used in a new progression rule.")

        tgt_cls = None
        if target_class_id is not None:
            tgt_cls = session.scalar(
                select(AcademicClass).where(
                    AcademicClass.organization_id == organization_id,
                    AcademicClass.school_id == school_id,
                    AcademicClass.config_id == config_id,
                    AcademicClass.id == target_class_id,
                )
            )
            if tgt_cls is None:
                raise NotFound("Target academic class not found in this configuration.")
            if tgt_cls.status != ACTIVE:
                raise InvalidInput("Inactive target academic class cannot be assigned in a progression rule.")

        for stream_id, label in ((source_stream_id, "source_stream_id"), (target_stream_id, "target_stream_id")):
            if stream_id is not None:
                st = session.scalar(
                    select(AcademicStream).where(
                        AcademicStream.organization_id == organization_id,
                        AcademicStream.school_id == school_id,
                        AcademicStream.config_id == config_id,
                        AcademicStream.id == stream_id,
                    )
                )
                if st is None:
                    raise NotFound(f"{label} not found in this configuration.")
                if st.status != ACTIVE:
                    raise InvalidInput(f"Inactive {label} cannot be used in a progression rule.")

        if source_stream_id is not None and not src_cls.allows_streams:
            raise InvalidInput("The source class does not allow streams.")
        if target_stream_id is not None and not tgt_cls.allows_streams:
            raise InvalidInput("The destination class does not allow streams.")

        row = AcademicProgressionRule(
            organization_id=organization_id,
            school_id=school_id,
            config_id=config_id,
            rule_name=clean_name,
            source_class_id=source_class_id,
            source_stream_id=source_stream_id,
            outcome_type=clean_outcome,
            target_class_id=target_class_id,
            target_stream_id=target_stream_id,
            is_default=is_default,
            requires_approval=requires_approval,
            criteria_json=criteria_json,
            effective_from=effective_from,
            effective_to=effective_to,
            status=DRAFT,
            created_by_user_id=user_id,
        )
        _assert_not_duplicate(
            row, _progression_peers(session, organization_id, school_id, config_id, (DRAFT, ACTIVE, "RETIRED"))
        )
        session.add(row)
        session.flush()
        tenant_event(
            session,
            ctx,
            "academic.progression_rule.created",
            row,
            changes={"rule_name": clean_name, "outcome_type": clean_outcome},
        )
        session.refresh(row)
        return row


def activate_progression_rule_for_user(
    session: Session,
    *,
    user_id: int,
    organization_id: int,
    school_id: int,
    rule_id: int,
    expected_row_version: int,
    correlation_id: str | None = None,
) -> AcademicProgressionRule:
    ctx = _context(session, user_id, organization_id, "academic_progression.manage", correlation_id)
    with service_transaction(session):
        org, school, _ = _require_school(session, ctx, school_id, "academic_progression.manage", lock_school=True)
        row = session.scalar(
            select(AcademicProgressionRule)
            .where(
                AcademicProgressionRule.organization_id == organization_id,
                AcademicProgressionRule.school_id == school_id,
                AcademicProgressionRule.id == rule_id,
            )
            .with_for_update()
        )
        if row is None:
            raise NotFound("Progression rule not found.")
        _check_version(row, expected_row_version, "AcademicProgressionRule")
        if row.status != DRAFT:
            raise Conflict("Only DRAFT progression rules can be activated.")
        # F-43: the configuration may have been locked or archived, or classes retired, since the
        # draft was written; revalidate at activation.
        cfg = _require_config(session, organization_id, school_id, row.config_id, for_update=True)
        _assert_progression_config(cfg, row.effective_from, _school_today(org, school))
        for cls_id in {row.source_class_id, row.target_class_id} - {None}:
            cls = session.scalar(
                select(AcademicClass).where(
                    AcademicClass.organization_id == organization_id,
                    AcademicClass.config_id == row.config_id,
                    AcademicClass.id == cls_id,
                )
            )
            if cls is None or cls.status != ACTIVE:
                raise Conflict("A class referenced by this progression rule is no longer active.")

        # RISK-SF-008: also revalidates drafts written before these rules were enforced.
        if row.outcome_type == "GRADUATE" and row.target_stream_id is not None:
            raise Conflict("GRADUATE progression rules must not specify target_stream_id.")
        for cls_id, stream_id in ((row.source_class_id, row.source_stream_id), (row.target_class_id, row.target_stream_id)):
            if stream_id is None:
                continue
            cls = session.scalar(select(AcademicClass).where(AcademicClass.id == cls_id, AcademicClass.organization_id == organization_id))
            stream = session.scalar(
                select(AcademicStream).where(AcademicStream.id == stream_id, AcademicStream.organization_id == organization_id)
            )
            if cls is None or not cls.allows_streams:
                raise Conflict("A class referenced by this progression rule does not allow streams.")
            if stream is None or stream.status != ACTIVE:
                raise Conflict("A stream referenced by this progression rule is no longer active.")

        if row.is_default:
            peers = session.scalars(
                select(AcademicProgressionRule)
                .where(
                    AcademicProgressionRule.organization_id == organization_id,
                    AcademicProgressionRule.school_id == school_id,
                    AcademicProgressionRule.config_id == row.config_id,
                    AcademicProgressionRule.source_class_id == row.source_class_id,
                    AcademicProgressionRule.source_stream_id == row.source_stream_id,
                    AcademicProgressionRule.is_default.is_(True),
                    AcademicProgressionRule.status.in_((ACTIVE, "RETIRED")),
                    AcademicProgressionRule.id != row.id,
                )
                .with_for_update()
            ).all()
            for peer in peers:
                if _progression_overlap(peer.effective_from, peer.effective_to, row.effective_from, row.effective_to):
                    raise Conflict(
                        "An active or historically effective default progression rule already exists "
                        "for this class and period."
                    )

        peers = _progression_peers(session, organization_id, school_id, row.config_id, (ACTIVE, "RETIRED"))
        _assert_not_duplicate(row, peers)
        stream_classes = set(
            session.scalars(
                select(AcademicClass.id).where(
                    AcademicClass.organization_id == organization_id,
                    AcademicClass.config_id == row.config_id,
                    AcademicClass.allows_streams.is_(True),
                )
            )
        )
        if _closes_progression_cycle(row, peers, stream_classes):
            raise Conflict(
                "Activating this rule would create a circular progression chain between classes. "
                "Review the active rules of these classes and retire or cancel one first."
            )

        row.status = ACTIVE
        row.row_version += 1
        session.flush()
        tenant_event(
            session,
            ctx,
            "academic.progression_rule.activated",
            row,
            changes={"outcome_type": row.outcome_type},
        )
        session.refresh(row)
        return row


def retire_progression_rule_for_user(
    session: Session,
    *,
    user_id: int,
    organization_id: int,
    school_id: int,
    rule_id: int,
    expected_row_version: int,
    correlation_id: str | None = None,
) -> AcademicProgressionRule:
    ctx = _context(session, user_id, organization_id, "academic_progression.manage", correlation_id)
    with service_transaction(session):
        org, school, _ = _require_school(session, ctx, school_id, "academic_progression.manage", lock_school=True)
        row = session.scalar(
            select(AcademicProgressionRule)
            .where(
                AcademicProgressionRule.organization_id == organization_id,
                AcademicProgressionRule.school_id == school_id,
                AcademicProgressionRule.id == rule_id,
            )
            .with_for_update()
        )
        if row is None:
            raise NotFound("Progression rule not found.")
        _check_version(row, expected_row_version, "AcademicProgressionRule")
        if row.status in ("RETIRED", "CANCELLED"):
            raise Conflict("Progression rule is already retired.")

        # F-12: retirement preserves the period a rule actually governed; a rule that never took
        # effect is cancelled and is never historical authority.
        today = _school_today(org, school)
        if row.status == DRAFT or row.effective_from >= today:
            row.status = "CANCELLED"
        else:
            if row.effective_to is None or row.effective_to > today:
                row.effective_to = today
            row.status = "RETIRED"
        row.row_version += 1
        session.flush()
        tenant_event(
            session,
            ctx,
            "academic.progression_rule.retired",
            row,
            changes={"status": row.status, "effective_to": row.effective_to},
        )
        session.refresh(row)
        return row


def resolve_progression_for_user(
    session: Session,
    *,
    user_id: int,
    organization_id: int,
    school_id: int,
    config_id: int,
    source_class_id: int,
    source_stream_id: int | None = None,
    as_of: date,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    """Read-only progression pathway preview without creating any student records."""
    ctx = _context(session, user_id, organization_id, "academic.view", correlation_id)
    _require_school(session, ctx, school_id, "academic.view")
    eval_date = date_value(as_of, "as_of")
    candidates = session.scalars(
        select(AcademicProgressionRule).where(
            AcademicProgressionRule.organization_id == organization_id,
            AcademicProgressionRule.school_id == school_id,
            AcademicProgressionRule.config_id == config_id,
            AcademicProgressionRule.source_class_id == source_class_id,
            AcademicProgressionRule.status.in_((ACTIVE, "RETIRED")),
            AcademicProgressionRule.effective_from <= eval_date,
            or_(AcademicProgressionRule.effective_to.is_(None), AcademicProgressionRule.effective_to > eval_date),
        )
    ).all()
    matching = [
        r
        for r in candidates
        if r.source_stream_id is None or r.source_stream_id == source_stream_id
    ]
    matching.sort(
        key=lambda r: (
            0 if (source_stream_id is not None and r.source_stream_id == source_stream_id) else 1,
            0 if r.is_default else 1,
            -r.id,
        )
    )
    return {
        "config_id": config_id,
        "source_class_id": source_class_id,
        "source_stream_id": source_stream_id,
        "as_of": eval_date,
        "default_rule": matching[0] if matching else None,
        "available_pathways": matching,
    }
