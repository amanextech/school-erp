"""Services for SCH-032: Academic Year Rollover & Configuration Cloning."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import hashlib
import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.academics.extended_models import (
    AcademicMediumAssignment,
    CurriculumOffering,
    SchoolShift,
    SchoolWorkingPattern,
    SubjectGroup,
)
from app.academics.extended_service import _enforce_school_ctx, _require_school, campus_record_assignment
from app.academics.models import (
    ACTIVE,
    DRAFT,
    AcademicCalendarEntry,
    AcademicClass,
    AcademicLevel,
    AcademicProgressionRule,
    AcademicSection,
    AcademicStream,
    AcademicTerm,
    AcademicYear,
    SchoolAcademicConfig,
)
from app.academics.planning_models import (
    AcademicCampusAssociation,
    AcademicCapacityPlan,
    AcademicFacilityAssociation,
)
from app.academics.planning_service import clone_planning_associations
from app.academics.rollover_models import AcademicRolloverRun
from app.academics.service import _clone_config_hierarchy, _retired_master_skips, assert_year_dates_free
from app.audit.events import tenant_event
from app.authz.access import lock_organization, resolve
from app.authz.context import AuthContext
from app.errors import Conflict, InvalidInput, NotFound
from app.facilities.models import CampusFacility
from app.organizations.models import ACTIVE as ORG_ACTIVE, Campus, School, SchoolCampusAssignment

ROLLOVER_CATEGORIES = frozenset(
    {
        "CONFIG_HIERARCHY",
        "MEDIUM_ASSIGNMENTS",
        "CURRICULUM_OFFERINGS",
        "SUBJECT_GROUPS",
        "CAMPUS_ASSOCIATIONS",
        "FACILITY_ASSOCIATIONS",
        "ACADEMIC_TERMS",
        "WORKING_PATTERNS",
        "CAPACITY_PLANS",
        "PROGRESSION_RULES",
    }
)


def _rollover_request_fingerprint(
    *,
    source_academic_year_id: int,
    source_config_id: int | None,
    destination_year_code: str,
    destination_year_name: str,
    destination_starts_on: date,
    destination_ends_on: date,
    destination_config_code: str,
    destination_config_name: str,
    selected_categories: list[str],
    include_draft_capacity: bool,
) -> str:
    payload = {
        "source_academic_year_id": source_academic_year_id,
        "source_config_id": source_config_id,
        "destination_year_code": destination_year_code.strip().upper(),
        "destination_year_name": destination_year_name.strip(),
        "destination_starts_on": str(destination_starts_on),
        "destination_ends_on": str(destination_ends_on),
        "destination_config_code": destination_config_code.strip().upper(),
        "destination_config_name": destination_config_name.strip(),
        "selected_categories": sorted(c.strip().upper() for c in selected_categories if c and c.strip()),
        "include_draft_capacity": bool(include_draft_capacity),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


def _validate_categories(categories: list[str]) -> list[str]:
    cleaned = [c.strip().upper() for c in categories if c and c.strip()]
    if not cleaned:
        raise InvalidInput("At least one rollover category must be selected.")
    invalid = [c for c in cleaned if c not in ROLLOVER_CATEGORIES]
    if invalid:
        raise InvalidInput(f"Unsupported rollover categories: {', '.join(invalid)}.")
    cat_set = set(cleaned)
    if (cat_set - {"CONFIG_HIERARCHY"}) and "CONFIG_HIERARCHY" not in cat_set:
        raise InvalidInput("CONFIG_HIERARCHY is required when cloning configuration-dependent categories.")
    if "SUBJECT_GROUPS" in cat_set and "CURRICULUM_OFFERINGS" not in cat_set:
        raise InvalidInput("SUBJECT_GROUPS requires CURRICULUM_OFFERINGS.")
    return sorted(cat_set)


def _shift_term_dates(
    src_year: AcademicYear,
    term: AcademicTerm,
    dst_starts: date,
    dst_ends: date,
) -> tuple[date, date]:
    start_offset = (term.starts_on - src_year.starts_on).days
    duration = (term.ends_on - term.starts_on).days
    new_start = max(dst_starts, dst_starts + timedelta(days=max(0, start_offset)))
    new_end = min(dst_ends, new_start + timedelta(days=max(0, duration)))
    if new_end < new_start:
        new_end = new_start
    return new_start, new_end


def _campus_covers(assignments: list[SchoolCampusAssignment], campus_id: int, starts_on: date, ends_on: date) -> bool:
    """True when one ACTIVE assignment covers every day of [starts_on, ends_on] (inclusive year).

    SchoolCampusAssignment.ends_on is EXCLUSIVE, so the last destination day must fall before it.
    """
    return any(
        a.campus_id == campus_id
        and a.starts_on <= starts_on
        and (a.ends_on is None or ends_on < a.ends_on)
        for a in assignments
    )


def _carries_over(
    record: SchoolWorkingPattern | SchoolShift, assignments: list[SchoolCampusAssignment], starts_on: date, ends_on: date
) -> bool:
    """True for a School-wide record, and for a Campus record whose own assignment (L-6) covers the period."""
    if record.campus_id is None:
        return True
    own = campus_record_assignment(record, assignments)
    return own is not None and (own.ends_on is None or ends_on < own.ends_on)


def _active_assignments(session: Session, organization_id: int, school_id: int) -> list[SchoolCampusAssignment]:
    return list(
        session.scalars(
            select(SchoolCampusAssignment).where(
                SchoolCampusAssignment.organization_id == organization_id,
                SchoolCampusAssignment.school_id == school_id,
                SchoolCampusAssignment.status == ORG_ACTIVE,
            )
        ).all()
    )


def _capacity_candidates(
    session: Session,
    organization_id: int,
    school_id: int,
    src_year: AcademicYear,
    src_cfg: SchoolAcademicConfig,
    *,
    include_draft_capacity: bool,
    assignments: list[SchoolCampusAssignment],
    destination_starts_on: date,
    destination_ends_on: date,
) -> tuple[list[AcademicCapacityPlan], list[dict[str, Any]]]:
    """One rule for preview and execution: which source plans become destination DRAFT plans.

    Per slot, the APPROVED plan whose period reaches latest wins (deterministic even if several
    APPROVED periods exist); DRAFT/PENDING inputs are used only when requested and no APPROVED exists.
    Plans whose campus is inactive or not assigned for the whole destination year are reported, not
    silently dropped.
    """
    plans = list(
        session.scalars(
            select(AcademicCapacityPlan)
            .where(
                AcademicCapacityPlan.organization_id == organization_id,
                AcademicCapacityPlan.school_id == school_id,
                AcademicCapacityPlan.academic_year_id == src_year.id,
                AcademicCapacityPlan.config_id == src_cfg.id,
                AcademicCapacityPlan.status.in_(("APPROVED", "DRAFT", "PENDING_APPROVAL")),
            )
            .order_by(AcademicCapacityPlan.effective_from, AcademicCapacityPlan.id)
        ).all()
    )
    by_slot: dict[tuple[str, int, int], AcademicCapacityPlan] = {}
    for p in plans:
        slot = (p.scope_level, p.scope_ref_id or 0, p.campus_ref_id or 0)
        cur = by_slot.get(slot)
        if p.status == "APPROVED":
            if cur is None or cur.status != "APPROVED" or p.effective_from >= cur.effective_from:
                by_slot[slot] = p
        elif include_draft_capacity and cur is None:
            by_slot[slot] = p
    eligible: list[AcademicCapacityPlan] = []
    skipped: list[dict[str, Any]] = []
    for p in sorted(by_slot.values(), key=lambda x: x.id):
        if p.campus_id is not None:
            camp = session.get(Campus, p.campus_id)
            if (
                camp is None
                or camp.status != ORG_ACTIVE
                or not _campus_covers(assignments, p.campus_id, destination_starts_on, destination_ends_on)
            ):
                skipped.append(
                    {
                        "kind": "CAPACITY_PLAN",
                        "source_id": p.id,
                        "campus_id": p.campus_id,
                        "reason": "CAMPUS_INACTIVE_OR_UNASSIGNED",
                    }
                )
                continue
        eligible.append(p)
    return eligible, skipped


def _progression_candidates(
    session: Session, organization_id: int, school_id: int, src_cfg: SchoolAcademicConfig
) -> tuple[list[AcademicProgressionRule], list[dict[str, Any]]]:
    """One rule for preview and execution: a rule is carried only when every target it names can
    be mapped into the destination configuration (F-38); nothing is silently nulled."""
    class_ids = set(session.scalars(select(AcademicClass.id).where(AcademicClass.config_id == src_cfg.id)).all())
    stream_ids = set(session.scalars(select(AcademicStream.id).where(AcademicStream.config_id == src_cfg.id)).all())
    eligible: list[AcademicProgressionRule] = []
    skipped: list[dict[str, Any]] = []
    for rule in session.scalars(
        select(AcademicProgressionRule)
        .where(
            AcademicProgressionRule.organization_id == organization_id,
            AcademicProgressionRule.school_id == school_id,
            AcademicProgressionRule.config_id == src_cfg.id,
            AcademicProgressionRule.status == ACTIVE,
        )
        .order_by(AcademicProgressionRule.id)
    ).all():
        reason = None
        if rule.source_class_id not in class_ids:
            reason = "SOURCE_CLASS_NOT_MAPPED"
        elif rule.target_class_id is not None and rule.target_class_id not in class_ids:
            reason = "TARGET_CLASS_NOT_MAPPED"
        elif any(s is not None and s not in stream_ids for s in (rule.source_stream_id, rule.target_stream_id)):
            reason = "STREAM_NOT_MAPPED"
        if reason is None:
            eligible.append(rule)
        else:
            skipped.append({"kind": "PROGRESSION_RULE", "source_id": rule.id, "reason": reason})
    return eligible, skipped


def preview_academic_rollover(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    *,
    source_academic_year_id: int,
    source_config_id: int | None = None,
    destination_year_code: str,
    destination_year_name: str,
    destination_starts_on: date,
    destination_ends_on: date,
    destination_config_code: str,
    destination_config_name: str,
    selected_categories: list[str],
    include_draft_capacity: bool = False,
) -> dict[str, Any]:
    """Non-mutating SCH-032 rollover preview with dependency, date, and availability diagnostics."""
    _enforce_school_ctx(ctx, school_id)
    access = resolve(session, ctx)
    access.require("academic.view", school_id)
    access.require_resource("academic.view", school_id, "ACADEMIC_YEAR", source_academic_year_id)  # R2
    _require_school(session, organization_id, school_id, require_active=False)

    cats = _validate_categories(selected_categories)
    if destination_ends_on <= destination_starts_on:
        raise InvalidInput("destination_ends_on must be after destination_starts_on.")

    src_year = session.scalar(
        select(AcademicYear).where(
            AcademicYear.organization_id == organization_id,
            AcademicYear.school_id == school_id,
            AcademicYear.id == source_academic_year_id,
        )
    )
    if src_year is None:
        raise NotFound("Source academic year not found.")

    eff_src_cfg_id = source_config_id or src_year.academic_config_id
    if eff_src_cfg_id is None:
        raise InvalidInput("Source academic year has no academic_config_id; provide source_config_id.")
    src_cfg = session.scalar(
        select(SchoolAcademicConfig).where(
            SchoolAcademicConfig.organization_id == organization_id,
            SchoolAcademicConfig.school_id == school_id,
            SchoolAcademicConfig.id == eff_src_cfg_id,
        )
    )
    if src_cfg is None:
        raise NotFound("Source academic configuration not found.")

    conflicts: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    dst_yr_code = destination_year_code.strip().upper()
    dst_cfg_code = destination_config_code.strip().upper()
    if (
        session.scalar(
            select(AcademicYear.id).where(
                AcademicYear.organization_id == organization_id,
                AcademicYear.school_id == school_id,
                AcademicYear.year_code == dst_yr_code,
            )
        )
        is not None
    ):
        conflicts.append({"code": "DESTINATION_YEAR_EXISTS", "message": f"Academic year '{dst_yr_code}' already exists."})
    if (
        session.scalar(
            select(SchoolAcademicConfig.id).where(
                SchoolAcademicConfig.organization_id == organization_id,
                SchoolAcademicConfig.school_id == school_id,
                SchoolAcademicConfig.config_code == dst_cfg_code,
            )
        )
        is not None
    ):
        conflicts.append({"code": "DESTINATION_CONFIG_EXISTS", "message": f"Academic config '{dst_cfg_code}' already exists."})
    try:
        # SCH-POLICY-002: the destination succeeds the source, so it may not share dates with it.
        assert_year_dates_free(
            session, organization_id, school_id, starts_on=destination_starts_on, ends_on=destination_ends_on,
            lineage=src_cfg.config_code.casefold(), effective=False, successor_of=src_year.id, lock=False,
        )
    except Conflict as exc:
        conflicts.append({"code": "DESTINATION_YEAR_OVERLAP", "message": str(exc)})

    eligible_counts: dict[str, int] = {
        "levels": len(session.scalars(select(AcademicLevel.id).where(AcademicLevel.config_id == src_cfg.id)).all()),
        "streams": len(session.scalars(select(AcademicStream.id).where(AcademicStream.config_id == src_cfg.id)).all()),
        "classes": len(session.scalars(select(AcademicClass.id).where(AcademicClass.config_id == src_cfg.id)).all()),
        "sections": len(session.scalars(select(AcademicSection.id).where(AcademicSection.config_id == src_cfg.id)).all()),
    }

    if "MEDIUM_ASSIGNMENTS" in cats:
        eligible_counts["medium_assignments"] = len(
            session.scalars(
                select(AcademicMediumAssignment.id).where(
                    AcademicMediumAssignment.config_id == src_cfg.id,
                    AcademicMediumAssignment.status == ACTIVE,
                )
            ).all()
        )
    if "CURRICULUM_OFFERINGS" in cats:
        eligible_counts["curriculum_offerings"] = len(
            session.scalars(
                select(CurriculumOffering.id).where(
                    CurriculumOffering.config_id == src_cfg.id,
                    CurriculumOffering.status == ACTIVE,
                )
            ).all()
        )
    if "SUBJECT_GROUPS" in cats:
        eligible_counts["subject_groups"] = len(
            session.scalars(
                select(SubjectGroup.id).where(
                    SubjectGroup.config_id == src_cfg.id,
                    SubjectGroup.status == ACTIVE,
                )
            ).all()
        )

    master_skips = _retired_master_skips(
        session,
        src_cfg,
        include_medium_assignments="MEDIUM_ASSIGNMENTS" in cats,
        include_curriculum_offerings="CURRICULUM_OFFERINGS" in cats,
        include_subject_groups="SUBJECT_GROUPS" in cats,
    )
    for kind, key in (("TEACHING_MEDIUM", "medium_assignments"), ("ACADEMIC_SUBJECT", "curriculum_offerings")):
        if key in eligible_counts:
            eligible_counts[key] -= sum(1 for s in master_skips if s["kind"] == kind)
    if master_skips:
        warnings.append(
            {
                "code": "RETIRED_MASTERS_NOT_COPIED",
                "message": f"{len(master_skips)} reference(s) to retired or inactive masters will not be copied.",
                "items": master_skips,
            }
        )
    school = _require_school(session, organization_id, school_id)
    if src_year.calendar_timezone and school.timezone and src_year.calendar_timezone != school.timezone:
        warnings.append(
            {
                "code": "CALENDAR_TIMEZONE_CARRIED_FROM_SOURCE_YEAR",
                "message": f"The destination year keeps the source year's calendar timezone {src_year.calendar_timezone}.",
            }
        )

    skipped_associations: list[dict[str, Any]] = []
    assignments = _active_assignments(session, organization_id, school_id)

    def _campus_ok(cid: int) -> bool:
        return _campus_covers(assignments, cid, destination_starts_on, destination_ends_on)

    if "CAMPUS_ASSOCIATIONS" in cats:
        ca_rows = list(
            session.scalars(
                select(AcademicCampusAssociation).where(
                    AcademicCampusAssociation.config_id == src_cfg.id,
                    AcademicCampusAssociation.status == ACTIVE,
                )
            ).all()
        )
        ca_ok = 0
        for ca in ca_rows:
            camp = session.get(Campus, ca.campus_id)
            if camp is None or camp.status != ORG_ACTIVE or not _campus_ok(ca.campus_id):
                skipped_associations.append(
                    {"kind": "CAMPUS_ASSOCIATION", "source_id": ca.id, "campus_id": ca.campus_id, "reason": "CAMPUS_INACTIVE_OR_UNASSIGNED"}
                )
            else:
                ca_ok += 1
        eligible_counts["campus_associations"] = ca_ok

    if "FACILITY_ASSOCIATIONS" in cats:
        fa_rows = list(
            session.scalars(
                select(AcademicFacilityAssociation).where(
                    AcademicFacilityAssociation.config_id == src_cfg.id,
                    AcademicFacilityAssociation.status == ACTIVE,
                )
            ).all()
        )
        fa_ok = 0
        for fa in fa_rows:
            fac = session.get(CampusFacility, fa.facility_id)
            if fac is None or fac.status != ACTIVE or not _campus_ok(fa.campus_id):
                skipped_associations.append(
                    {"kind": "FACILITY_ASSOCIATION", "source_id": fa.id, "campus_id": fa.campus_id, "facility_id": fa.facility_id, "reason": "FACILITY_OR_CAMPUS_UNAVAILABLE"}
                )
            else:
                fa_ok += 1
        eligible_counts["facility_associations"] = fa_ok

    term_preview: list[dict[str, Any]] = []
    if "ACADEMIC_TERMS" in cats:
        terms = list(
            session.scalars(
                select(AcademicTerm)
                .where(
                    AcademicTerm.organization_id == organization_id,
                    AcademicTerm.school_id == school_id,
                    AcademicTerm.academic_year_id == src_year.id,
                    AcademicTerm.status == ACTIVE,
                )
                .order_by(AcademicTerm.display_order, AcademicTerm.id)
            ).all()
        )
        prev_end: date | None = None
        for t in terms:
            ns, ne = _shift_term_dates(src_year, t, destination_starts_on, destination_ends_on)
            if ns > destination_ends_on or ne <= ns or (prev_end is not None and ns <= prev_end):
                conflicts.append(
                    {
                        "code": "TERM_DATE_COLLAPSE_OR_OVERLAP",
                        "message": f"Shifted term '{t.term_code}' ({ns}..{ne}) collapses or overlaps within destination year bounds.",
                    }
                )
            prev_end = ne
            term_preview.append(
                {
                    "source_term_id": t.id,
                    "term_code": t.term_code,
                    "name": t.name,
                    "proposed_starts_on": str(ns),
                    "proposed_ends_on": str(ne),
                }
            )
        eligible_counts["academic_terms"] = len(term_preview)

    if "WORKING_PATTERNS" in cats:
        school_wide_cnt = len(
            session.scalars(
                select(SchoolWorkingPattern.id).where(
                    SchoolWorkingPattern.organization_id == organization_id,
                    SchoolWorkingPattern.school_id == school_id,
                    SchoolWorkingPattern.academic_year_id.is_(None),
                    SchoolWorkingPattern.status == ACTIVE,
                )
            ).all()
        )
        yr_patterns = list(
            session.scalars(
                select(SchoolWorkingPattern).where(
                    SchoolWorkingPattern.organization_id == organization_id,
                    SchoolWorkingPattern.school_id == school_id,
                    SchoolWorkingPattern.academic_year_id == src_year.id,
                    SchoolWorkingPattern.status == ACTIVE,
                )
            ).all()
        )
        wp_ok = 0
        for wp in yr_patterns:
            if wp.campus_id is not None:
                camp = session.get(Campus, wp.campus_id)
                if camp is None or camp.status != ORG_ACTIVE or not _campus_ok(wp.campus_id):
                    skipped_associations.append(
                        {"kind": "WORKING_PATTERN", "source_id": wp.id, "campus_id": wp.campus_id, "reason": "CAMPUS_INACTIVE_OR_UNASSIGNED"}
                    )
                    continue
                if not _carries_over(wp, assignments, destination_starts_on, destination_ends_on):
                    skipped_associations.append(
                        {"kind": "WORKING_PATTERN", "source_id": wp.id, "campus_id": wp.campus_id, "reason": "EARLIER_CAMPUS_ASSIGNMENT"}
                    )
                    continue
            dst_pcode = f"{wp.pattern_code}_{dst_yr_code}"[:40]
            if (
                session.scalar(
                    select(SchoolWorkingPattern.id).where(
                        SchoolWorkingPattern.organization_id == organization_id,
                        SchoolWorkingPattern.school_id == school_id,
                        SchoolWorkingPattern.pattern_code == dst_pcode,
                    )
                )
                is not None
            ):
                conflicts.append(
                    {"code": "WORKING_PATTERN_CODE_EXISTS", "message": f"Working pattern '{dst_pcode}' already exists."}
                )
                continue
            wp_ok += 1
        eligible_counts["working_patterns_reused_school_wide"] = school_wide_cnt
        eligible_counts["working_patterns_year_specific"] = wp_ok

    reusable_shifts = sum(
        1
        for shift in session.scalars(
            select(SchoolShift).where(
                SchoolShift.organization_id == organization_id,
                SchoolShift.school_id == school_id,
                SchoolShift.status == ACTIVE,
                (SchoolShift.effective_to.is_(None)) | (SchoolShift.effective_to >= destination_starts_on),
            )
        ).all()
        # A Campus shift left from an assignment that will be over is not reused (L-6).
        if _carries_over(shift, assignments, destination_starts_on, destination_starts_on)
    )
    eligible_counts["reusable_active_shifts"] = reusable_shifts

    capacity_preview: list[dict[str, Any]] = []
    if "CAPACITY_PLANS" in cats:
        cap_eligible, cap_skipped = _capacity_candidates(
            session,
            organization_id,
            school_id,
            src_year,
            src_cfg,
            include_draft_capacity=include_draft_capacity,
            assignments=assignments,
            destination_starts_on=destination_starts_on,
            destination_ends_on=destination_ends_on,
        )
        skipped_associations.extend(cap_skipped)
        for p in cap_eligible:
            seats = p.approved_capacity if p.status == "APPROVED" else p.planned_capacity
            capacity_preview.append(
                {
                    "source_plan_id": p.id,
                    "source_status": p.status,
                    "scope_level": p.scope_level,
                    "proposed_draft_capacity": seats,
                    "destination_status": DRAFT,
                }
            )
        eligible_counts["capacity_plans"] = len(capacity_preview)

    if "PROGRESSION_RULES" in cats:
        prog_eligible, prog_preview_skipped = _progression_candidates(session, organization_id, school_id, src_cfg)
        eligible_counts["progression_rules"] = len(prog_eligible)
        skipped_associations.extend(prog_preview_skipped)

    dated_entries = len(
        session.scalars(
            select(AcademicCalendarEntry.id).where(
                AcademicCalendarEntry.organization_id == organization_id,
                AcademicCalendarEntry.school_id == school_id,
                AcademicCalendarEntry.academic_year_id == src_year.id,
            )
        ).all()
    )
    if dated_entries:
        warnings.append(
            {
                "code": "CALENDAR_ENTRIES_REQUIRE_REVIEW",
                "message": f"{dated_entries} dated calendar entr(y/ies) are not carried forward; review and recreate them for the destination year.",
            }
        )

    if skipped_associations:
        warnings.append(
            {
                "code": "SKIPPED_ASSOCIATIONS",
                "message": f"{len(skipped_associations)} association(s) cannot be carried forward to destination dates.",
            }
        )

    return {
        "source_academic_year_id": src_year.id,
        "source_config_id": src_cfg.id,
        "destination_year_code": dst_yr_code,
        "destination_config_code": dst_cfg_code,
        "selected_categories": cats,
        "can_execute": len(conflicts) == 0,
        "conflicts": conflicts,
        "warnings": warnings,
        "eligible_counts": eligible_counts,
        "skipped_associations": skipped_associations,
        "term_mapping_preview": term_preview,
        "capacity_inputs_preview": capacity_preview,
    }


def execute_academic_rollover(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    *,
    idempotency_key: str,
    source_academic_year_id: int,
    source_config_id: int | None = None,
    destination_year_code: str,
    destination_year_name: str,
    destination_starts_on: date,
    destination_ends_on: date,
    destination_config_code: str,
    destination_config_name: str,
    selected_categories: list[str],
    include_draft_capacity: bool = False,
) -> AcademicRolloverRun:
    """Atomic, idempotent SCH-032 rollover execution (creates DRAFT destination config/year/plans).

    Concurrent executions for one School are serialized on the School row (locking reads first, per
    the transaction lock order). A concurrent identical replay therefore waits and returns the stored
    run instead of failing on a destination uniqueness conflict.
    """
    _enforce_school_ctx(ctx, school_id)
    lock_organization(session, organization_id, exclusive=False)
    session.scalar(
        select(School.id)
        .where(School.organization_id == organization_id, School.id == school_id)
        .with_for_update()
    )
    access = resolve(session, ctx)
    access.require("academic.manage", school_id)
    access.require("academic_calendar.manage", school_id)
    # R2: the source year must be unrestricted; cloning copies departments, so fail closed under a DEPARTMENT restriction.
    access.require_resource("academic_calendar.manage", school_id, "ACADEMIC_YEAR", source_academic_year_id)
    access.require_unconfined("academic.manage", ("DEPARTMENT",), school_id)
    _require_school(session, organization_id, school_id, require_active=True)

    clean_key = idempotency_key.strip()
    if not clean_key or len(clean_key) > 64:
        raise InvalidInput("idempotency_key must be 1-64 characters.")

    req_fingerprint = _rollover_request_fingerprint(
        source_academic_year_id=source_academic_year_id,
        source_config_id=source_config_id,
        destination_year_code=destination_year_code,
        destination_year_name=destination_year_name,
        destination_starts_on=destination_starts_on,
        destination_ends_on=destination_ends_on,
        destination_config_code=destination_config_code,
        destination_config_name=destination_config_name,
        selected_categories=selected_categories,
        include_draft_capacity=include_draft_capacity,
    )

    existing_run = session.scalar(
        select(AcademicRolloverRun)
        .where(
            AcademicRolloverRun.organization_id == organization_id,
            AcademicRolloverRun.school_id == school_id,
            AcademicRolloverRun.idempotency_key == clean_key,
        )
        .with_for_update()
    )
    if existing_run is not None:
        if (existing_run.diagnostics_json or {}).get("request_fingerprint") != req_fingerprint:
            raise Conflict("Idempotency key already used with different rollover parameters.")
        return existing_run

    cats = _validate_categories(selected_categories)
    if destination_ends_on <= destination_starts_on:
        raise InvalidInput("destination_ends_on must be after destination_starts_on.")

    src_year = session.scalar(
        select(AcademicYear).where(
            AcademicYear.organization_id == organization_id,
            AcademicYear.school_id == school_id,
            AcademicYear.id == source_academic_year_id,
        )
    )
    if src_year is None:
        raise NotFound("Source academic year not found.")

    eff_src_cfg_id = source_config_id or src_year.academic_config_id
    if eff_src_cfg_id is None:
        raise InvalidInput("Source academic year has no academic_config_id.")
    src_cfg = session.scalar(
        select(SchoolAcademicConfig).where(
            SchoolAcademicConfig.organization_id == organization_id,
            SchoolAcademicConfig.school_id == school_id,
            SchoolAcademicConfig.id == eff_src_cfg_id,
        )
    )
    if src_cfg is None:
        raise NotFound("Source academic configuration not found.")

    dst_yr_code = destination_year_code.strip().upper()
    dst_cfg_code = destination_config_code.strip().upper()
    if (
        session.scalar(
            select(AcademicYear.id).where(
                AcademicYear.organization_id == organization_id,
                AcademicYear.school_id == school_id,
                AcademicYear.year_code == dst_yr_code,
            )
        )
        is not None
    ):
        raise Conflict(f"Destination academic year '{dst_yr_code}' already exists.")
    if (
        session.scalar(
            select(SchoolAcademicConfig.id).where(
                SchoolAcademicConfig.organization_id == organization_id,
                SchoolAcademicConfig.school_id == school_id,
                SchoolAcademicConfig.config_code == dst_cfg_code,
            )
        )
        is not None
    ):
        raise Conflict(f"Destination academic config '{dst_cfg_code}' already exists.")
    assert_year_dates_free(
        session, organization_id, school_id, starts_on=destination_starts_on, ends_on=destination_ends_on,
        lineage=src_cfg.config_code.casefold(), effective=False, successor_of=src_year.id,
    )

    # 1. Create destination SchoolAcademicConfig in DRAFT state
    # Half-open [effective_from, effective_to) requires +1 day on inclusive destination_ends_on
    dst_eff_to = destination_ends_on + timedelta(days=1)
    dst_cfg = SchoolAcademicConfig(
        organization_id=organization_id,
        school_id=school_id,
        config_code=dst_cfg_code,
        name=destination_config_name.strip(),
        version_number=1,
        source_board_id=src_cfg.source_board_id,
        source_template_version_id=src_cfg.source_template_version_id,
        status=DRAFT,
        effective_from=destination_starts_on,
        effective_to=dst_eff_to,
        is_locked_for_history=False,
        created_by_user_id=ctx.actor_user_id,
        row_version=1,
    )
    session.add(dst_cfg)
    session.flush()

    # 2. Clone hierarchy and only the selected configuration-scoped categories
    assoc_diag = _clone_config_hierarchy(
        session,
        src_cfg,
        dst_cfg,
        include_medium_assignments=("MEDIUM_ASSIGNMENTS" in cats),
        include_curriculum_offerings=("CURRICULUM_OFFERINGS" in cats),
        include_subject_groups=("SUBJECT_GROUPS" in cats),
        include_campus_associations=("CAMPUS_ASSOCIATIONS" in cats),
        include_facility_associations=("FACILITY_ASSOCIATIONS" in cats),
    )

    # 3. Create destination AcademicYear in DRAFT state
    dst_year = AcademicYear(
        organization_id=organization_id,
        school_id=school_id,
        academic_config_id=dst_cfg.id,
        year_code=dst_yr_code,
        name=destination_year_name.strip(),
        starts_on=destination_starts_on,
        ends_on=destination_ends_on,
        calendar_timezone=src_year.calendar_timezone,
        calendar_settings_json=dict(src_year.calendar_settings_json) if src_year.calendar_settings_json else None,
        status=DRAFT,
        row_version=1,
    )
    session.add(dst_year)
    session.flush()

    # Build code->id maps for destination classes/streams/sections (for capacity & progression rollover)
    dst_classes = {
        c.class_code: c.id
        for c in session.scalars(select(AcademicClass).where(AcademicClass.config_id == dst_cfg.id)).all()
    }
    src_classes = {
        c.id: c.class_code
        for c in session.scalars(select(AcademicClass).where(AcademicClass.config_id == src_cfg.id)).all()
    }
    class_map = {sid: dst_classes[code] for sid, code in src_classes.items() if code in dst_classes}

    dst_streams = {
        s.stream_code: s.id
        for s in session.scalars(select(AcademicStream).where(AcademicStream.config_id == dst_cfg.id)).all()
    }
    src_streams = {
        s.id: s.stream_code
        for s in session.scalars(select(AcademicStream).where(AcademicStream.config_id == src_cfg.id)).all()
    }
    stream_map = {sid: dst_streams[code] for sid, code in src_streams.items() if code in dst_streams}

    dst_sections = {
        (s.class_id, s.section_code): s.id
        for s in session.scalars(select(AcademicSection).where(AcademicSection.config_id == dst_cfg.id)).all()
    }
    src_sections = list(session.scalars(select(AcademicSection).where(AcademicSection.config_id == src_cfg.id)).all())
    section_map = {
        s.id: dst_sections[(class_map[s.class_id], s.section_code)]
        for s in src_sections
        if s.class_id in class_map and (class_map[s.class_id], s.section_code) in dst_sections
    }

    # 4. Terms (if selected)
    terms_copied = 0
    if "ACADEMIC_TERMS" in cats:
        prev_end: date | None = None
        for t in session.scalars(
            select(AcademicTerm)
            .where(
                AcademicTerm.organization_id == organization_id,
                AcademicTerm.school_id == school_id,
                AcademicTerm.academic_year_id == src_year.id,
                AcademicTerm.status == ACTIVE,
            )
            .order_by(AcademicTerm.display_order, AcademicTerm.id)
        ).all():
            ns, ne = _shift_term_dates(src_year, t, destination_starts_on, destination_ends_on)
            if ns > destination_ends_on or ne <= ns or (prev_end is not None and ns <= prev_end):
                raise InvalidInput(
                    f"Shifted term '{t.term_code}' ({ns}..{ne}) collapses or overlaps within destination year bounds."
                )
            prev_end = ne
            session.add(
                AcademicTerm(
                    organization_id=organization_id,
                    school_id=school_id,
                    academic_year_id=dst_year.id,
                    term_code=t.term_code,
                    name=t.name,
                    display_order=t.display_order,
                    starts_on=ns,
                    ends_on=ne,
                    status=ACTIVE,
                    row_version=1,
                )
            )
            terms_copied += 1

    # 4b. Year-specific Working Patterns (if selected; general School-wide patterns are reused in place)
    wp_copied = 0
    wp_skipped: list[dict[str, Any]] = []
    assignments = _active_assignments(session, organization_id, school_id)
    if "WORKING_PATTERNS" in cats:
        for wp in session.scalars(
            select(SchoolWorkingPattern).where(
                SchoolWorkingPattern.organization_id == organization_id,
                SchoolWorkingPattern.school_id == school_id,
                SchoolWorkingPattern.academic_year_id == src_year.id,
                SchoolWorkingPattern.status == ACTIVE,
            )
        ).all():
            if wp.campus_id is not None:
                camp = session.get(Campus, wp.campus_id)
                campus_ok = _campus_covers(assignments, wp.campus_id, destination_starts_on, destination_ends_on)
                if camp is None or camp.status != ORG_ACTIVE or not campus_ok:
                    wp_skipped.append(
                        {"kind": "WORKING_PATTERN", "source_id": wp.id, "campus_id": wp.campus_id, "reason": "CAMPUS_INACTIVE_OR_UNASSIGNED"}
                    )
                    continue
                if not _carries_over(wp, assignments, destination_starts_on, destination_ends_on):
                    wp_skipped.append(
                        {"kind": "WORKING_PATTERN", "source_id": wp.id, "campus_id": wp.campus_id, "reason": "EARLIER_CAMPUS_ASSIGNMENT"}
                    )
                    continue
            dst_pcode = f"{wp.pattern_code}_{dst_yr_code}"[:40]
            if (
                session.scalar(
                    select(SchoolWorkingPattern.id).where(
                        SchoolWorkingPattern.organization_id == organization_id,
                        SchoolWorkingPattern.school_id == school_id,
                        SchoolWorkingPattern.pattern_code == dst_pcode,
                    )
                )
                is not None
            ):
                raise Conflict(f"Destination working pattern '{dst_pcode}' already exists.")
            session.add(
                SchoolWorkingPattern(
                    organization_id=organization_id,
                    school_id=school_id,
                    campus_id=wp.campus_id,
                    academic_year_id=dst_year.id,
                    pattern_code=dst_pcode,
                    name=wp.name,
                    pattern_type=wp.pattern_type,
                    weekdays_json=list(wp.weekdays_json),
                    anchor_date=wp.anchor_date,
                    alternate_weekdays_json=list(wp.alternate_weekdays_json) if wp.alternate_weekdays_json is not None else None,
                    week_of_month_rules_json=dict(wp.week_of_month_rules_json) if wp.week_of_month_rules_json is not None else None,
                    effective_from=destination_starts_on,
                    effective_to=dst_eff_to,
                    status=DRAFT,
                    row_version=1,
                )
            )
            wp_copied += 1

    # 5. Capacity Plans (DRAFT only, never auto-approved, source approvals untouched)
    cap_copied = 0
    cap_skipped: list[dict[str, Any]] = []
    if "CAPACITY_PLANS" in cats:
        cap_eligible, cap_skipped = _capacity_candidates(
            session,
            organization_id,
            school_id,
            src_year,
            src_cfg,
            include_draft_capacity=include_draft_capacity,
            assignments=assignments,
            destination_starts_on=destination_starts_on,
            destination_ends_on=destination_ends_on,
        )
        for p in cap_eligible:
            nc = class_map.get(p.class_id) if p.class_id is not None else None
            nst = stream_map.get(p.stream_id) if p.stream_id is not None else None
            nsec = section_map.get(p.section_id) if p.section_id is not None else None
            if (p.class_id is not None and nc is None) or (p.stream_id is not None and nst is None) or (p.section_id is not None and nsec is None):
                cap_skipped.append({"kind": "CAPACITY_PLAN", "source_id": p.id, "reason": "SCOPE_NOT_MAPPED"})
                continue
            seats = p.approved_capacity if p.status == "APPROVED" else p.planned_capacity
            assert seats is not None
            session.add(
                AcademicCapacityPlan(
                    organization_id=organization_id,
                    school_id=school_id,
                    academic_year_id=dst_year.id,
                    config_id=dst_cfg.id,
                    scope_level=p.scope_level,
                    class_id=nc,
                    stream_id=nst,
                    section_id=nsec,
                    campus_id=p.campus_id,
                    revision_number=1,
                    planned_capacity=seats,
                    approved_capacity=None,
                    effective_from=destination_starts_on,
                    # Capacity plans use an INCLUSIVE end date bounded by the year's ends_on (NR-05).
                    effective_to=destination_ends_on,
                    remarks=f"Rolled over as DRAFT from source plan #{p.id}",
                    status=DRAFT,
                    created_by_user_id=ctx.actor_user_id,
                )
            )
            cap_copied += 1

    # 6. Progression Rules (DRAFT)
    prog_copied = 0
    prog_skipped: list[dict[str, Any]] = []
    if "PROGRESSION_RULES" in cats:
        prog_eligible, prog_skipped = _progression_candidates(session, organization_id, school_id, src_cfg)
        for pr in prog_eligible:
            sc = class_map[pr.source_class_id]
            tc = class_map.get(pr.target_class_id) if pr.target_class_id is not None else None
            sst = stream_map.get(pr.source_stream_id) if pr.source_stream_id is not None else None
            tst = stream_map.get(pr.target_stream_id) if pr.target_stream_id is not None else None
            session.add(
                AcademicProgressionRule(
                    organization_id=organization_id,
                    school_id=school_id,
                    config_id=dst_cfg.id,
                    rule_name=pr.rule_name,
                    source_class_id=sc,
                    target_class_id=tc,
                    source_stream_id=sst,
                    target_stream_id=tst,
                    outcome_type=pr.outcome_type,
                    is_default=pr.is_default,
                    requires_approval=pr.requires_approval,
                    criteria_json=dict(pr.criteria_json) if pr.criteria_json is not None else None,
                    effective_from=destination_starts_on,
                    effective_to=dst_eff_to,
                    status=DRAFT,
                    created_by_user_id=ctx.actor_user_id,
                    row_version=1,
                )
            )
            prog_copied += 1

    diagnostics = {
        "request_fingerprint": req_fingerprint,
        "association_diagnostics": assoc_diag,
        "working_pattern_skipped": wp_skipped,
        "capacity_plan_skipped": cap_skipped,
        "progression_rule_skipped": prog_skipped,
        "calendar_entries_requiring_review": len(
            session.scalars(
                select(AcademicCalendarEntry.id).where(
                    AcademicCalendarEntry.organization_id == organization_id,
                    AcademicCalendarEntry.school_id == school_id,
                    AcademicCalendarEntry.academic_year_id == src_year.id,
                )
            ).all()
        ),
        "counts": {
            "terms_copied": terms_copied,
            "working_patterns_copied": wp_copied,
            "capacity_plans_copied": cap_copied,
            "progression_rules_copied": prog_copied,
        },
    }
    run = AcademicRolloverRun(
        organization_id=organization_id,
        school_id=school_id,
        idempotency_key=clean_key,
        source_academic_year_id=src_year.id,
        source_config_id=src_cfg.id,
        destination_academic_year_id=dst_year.id,
        destination_config_id=dst_cfg.id,
        selected_categories_json=cats,
        diagnostics_json=diagnostics,
        status="COMPLETED",
        executed_by_user_id=ctx.actor_user_id,
        executed_at=datetime.now(timezone.utc),
    )
    session.add(run)
    session.flush()
    tenant_event(
        session,
        ctx,
        "academic_rollover_run.executed",
        run,
        changes={
            "source_academic_year_id": src_year.id,
            "destination_academic_year_id": dst_year.id,
            "destination_config_id": dst_cfg.id,
            "terms_copied": terms_copied,
            "capacity_plans_copied": cap_copied,
        },
    )
    return run


def get_rollover_run(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    run_id: int,
) -> AcademicRolloverRun:
    _enforce_school_ctx(ctx, school_id)
    _access = resolve(session, ctx)
    _access.require("academic.view", school_id)
    run = session.scalar(
        select(AcademicRolloverRun).where(
            AcademicRolloverRun.organization_id == organization_id,
            AcademicRolloverRun.school_id == school_id,
            AcademicRolloverRun.id == run_id,
        )
    )
    if run is None:
        raise NotFound("Academic rollover run not found.")
    for _yid in (run.source_academic_year_id, run.destination_academic_year_id):  # R2
        _access.require_resource("academic.view", school_id, "ACADEMIC_YEAR", _yid)
    return run
