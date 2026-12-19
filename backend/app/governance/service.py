"""Services for SCH-021 (Regulatory Profile & Identifiers), SCH-022 (Affiliations), and SCH-028 (Committees)."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, object_session

from app.academics.models import AcademicBoard, AcademicLevel, SchoolAcademicConfig
from app.audit.events import tenant_event
from app.authz.access import lock_organization, resolve
from app.authz.clock import assignment_in_force, current_marks
from app.authz.context import AuthContext, ScopeType
from app.authz.models import OrganizationMembership, RoleAssignment
from app.errors import AccessDenied, Conflict, InvalidInput, NotFound
from app.organizations.timezones import local_date_for_timezone
from app.governance.models import (
    AFFILIATION_KINDS,
    BODY_STATUSES,
    BODY_TYPES,
    ESTABLISHMENT_PRECISIONS,
    IDENTIFIER_TYPES,
    PERSON_TYPES,
    VERIFICATION_STATUSES,
    InstitutionalAppointment,
    InstitutionalBody,
    InstitutionalIdentifier,
    InstitutionalPerson,
    SchoolAffiliation,
    SchoolRegulatoryProfile,
)
from app.organizations.models import ACTIVE as ORG_ACTIVE
from app.organizations.school_scope import enforce_school_context as _enforce_school_ctx, require_school as _require_school


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _ctx_school_id(ctx: AuthContext) -> int | None:
    return next(iter(ctx.school_ids), None) if ctx.scope is ScopeType.SCHOOL else None


def _intervals_overlap(a_from: date, a_to: date | None, b_from: date, b_to: date | None) -> bool:
    if a_to is not None and a_to <= b_from:
        return False
    if b_to is not None and b_to <= a_from:
        return False
    return True


def _closed_overlap(a_from: date, a_to: date | None, b_from: date, b_to: date | None) -> bool:
    if a_to is not None and a_to < b_from:
        return False
    if b_to is not None and b_to < a_from:
        return False
    return True


# ── SCH-021: School Statutory & Regulatory Profile ──────────────────────────────────────────


def get_regulatory_profile(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int
) -> dict[str, Any]:
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("school_regulatory.view", school_id)
    _require_school(session, organization_id, school_id, require_active=False)

    profile = session.scalar(
        select(SchoolRegulatoryProfile).where(
            SchoolRegulatoryProfile.organization_id == organization_id,
            SchoolRegulatoryProfile.school_id == school_id,
        )
    )
    identifiers = list(
        session.scalars(
            select(InstitutionalIdentifier)
            .where(
                InstitutionalIdentifier.organization_id == organization_id,
                InstitutionalIdentifier.scope_type == ScopeType.SCHOOL.value,
                InstitutionalIdentifier.school_id == school_id,
            )
            .order_by(InstitutionalIdentifier.identifier_type, InstitutionalIdentifier.effective_from.desc())
        ).all()
    )
    # Derived academic grade coverage (distinct from declared_grade_coverage).
    active_cfg = session.scalar(
        select(SchoolAcademicConfig).where(
            SchoolAcademicConfig.organization_id == organization_id,
            SchoolAcademicConfig.school_id == school_id,
            SchoolAcademicConfig.status == "ACTIVE",
        )
    )
    derived_levels: list[str] = []
    if active_cfg is not None:
        derived_levels = list(
            session.scalars(
                select(AcademicLevel.name)
                .where(
                    AcademicLevel.organization_id == organization_id,
                    AcademicLevel.school_id == school_id,
                    AcademicLevel.config_id == active_cfg.id,
                    AcademicLevel.status == "ACTIVE",
                )
                .order_by(AcademicLevel.display_order)
            ).all()
        )
    return {
        "profile": profile,
        "derived_academic_levels": derived_levels,
        "identifiers": _annotate_identifiers(identifiers, _today_for(session, organization_id, school_id)),
    }


def upsert_regulatory_profile(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    *,
    establishment_precision: str,
    establishment_year: int | None = None,
    establishment_date: date | None = None,
    management_classification: str | None = None,
    school_classification: str | None = None,
    regulatory_authorities: list[str] | None = None,
    declared_grade_coverage: str | None = None,
    change_reason: str,
    expected_row_version: int | None = None,
) -> SchoolRegulatoryProfile:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("school_regulatory.manage", school_id)
    _require_school(session, organization_id, school_id, require_active=True)

    prec = establishment_precision.strip().upper()
    if prec not in ESTABLISHMENT_PRECISIONS:
        raise InvalidInput("Invalid establishment_precision.")
    if prec == "YEAR_ONLY":
        if establishment_year is None or establishment_date is not None:
            raise InvalidInput("YEAR_ONLY precision requires establishment_year and no establishment_date.")
        if establishment_year < 1700 or establishment_year > 2200:
            raise InvalidInput("establishment_year must be between 1700 and 2200.")
    elif prec == "EXACT_DATE":
        if establishment_date is None:
            raise InvalidInput("EXACT_DATE precision requires establishment_date.")
        establishment_year = establishment_date.year
    else:
        establishment_year = None
        establishment_date = None

    clean_reason = change_reason.strip()
    if not clean_reason:
        raise InvalidInput("change_reason is required.")

    existing = session.scalar(
        select(SchoolRegulatoryProfile)
        .where(
            SchoolRegulatoryProfile.organization_id == organization_id,
            SchoolRegulatoryProfile.school_id == school_id,
        )
        .with_for_update()
    )
    if existing is None:
        row = SchoolRegulatoryProfile(
            organization_id=organization_id,
            school_id=school_id,
            establishment_precision=prec,
            establishment_year=establishment_year,
            establishment_date=establishment_date,
            management_classification=management_classification.strip() if management_classification else None,
            school_classification=school_classification.strip() if school_classification else None,
            regulatory_authorities_json=regulatory_authorities,
            declared_grade_coverage=declared_grade_coverage.strip() if declared_grade_coverage else None,
            verification_status="INSTITUTION_PROVIDED",
            change_reason=clean_reason,
            updated_by_user_id=ctx.actor_user_id,
        )
        session.add(row)
        action = "school_regulatory_profile.created"
    else:
        if expected_row_version is None or existing.row_version != expected_row_version:
            raise Conflict("Regulatory profile was modified concurrently.")
        existing.establishment_precision = prec
        existing.establishment_year = establishment_year
        existing.establishment_date = establishment_date
        existing.management_classification = (
            management_classification.strip() if management_classification else None
        )
        existing.school_classification = school_classification.strip() if school_classification else None
        existing.regulatory_authorities_json = regulatory_authorities
        existing.declared_grade_coverage = (
            declared_grade_coverage.strip() if declared_grade_coverage else None
        )
        # Substantive profile edit resets external verification back to institution-provided.
        existing.verification_status = "INSTITUTION_PROVIDED"
        existing.verified_by_user_id = None
        existing.verified_at = None
        existing.change_reason = clean_reason
        existing.updated_by_user_id = ctx.actor_user_id
        existing.row_version += 1
        row = existing
        action = "school_regulatory_profile.updated"

    session.flush()
    tenant_event(
        session,
        ctx,
        action,
        row,
        changes={"school_id": school_id, "establishment_precision": prec},
    )
    return row


def verify_regulatory_profile(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    *,
    expected_row_version: int,
    verification_status: str,
    verification_notes: str | None = None,
) -> SchoolRegulatoryProfile:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("school_regulatory.verify", school_id)
    _require_school(session, organization_id, school_id, require_active=True)

    clean_vs = verification_status.strip().upper()
    if clean_vs not in VERIFICATION_STATUSES:
        raise InvalidInput("Invalid verification_status.")
    row = session.scalar(
        select(SchoolRegulatoryProfile)
        .where(
            SchoolRegulatoryProfile.organization_id == organization_id,
            SchoolRegulatoryProfile.school_id == school_id,
        )
        .with_for_update()
    )
    if row is None:
        raise NotFound("School regulatory profile not found.")
    if row.row_version != expected_row_version:
        raise Conflict("Regulatory profile was modified concurrently.")

    row.verification_status = clean_vs
    row.verification_notes = verification_notes.strip() if verification_notes else None
    row.verified_by_user_id = ctx.actor_user_id
    row.verified_at = _utcnow()
    row.row_version += 1
    session.flush()
    tenant_event(
        session,
        ctx,
        "school_regulatory_profile.verified",
        row,
        changes={"verification_status": clean_vs},
    )
    return row


# ── Reusable Institutional Identifiers (SCH-021 + future Trust) ─────────────────────────────


def list_institutional_identifiers(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    *,
    scope_type: ScopeType = ScopeType.SCHOOL,
    school_id: int | None = None,
    status: str | None = None,
) -> list[InstitutionalIdentifier]:
    if scope_type is ScopeType.SCHOOL:
        if school_id is None:
            raise InvalidInput("school_id is required for SCHOOL scope.")
        _enforce_school_ctx(ctx, school_id)
        resolve(session, ctx).require("school_regulatory.view", school_id)
        _require_school(session, organization_id, school_id, require_active=False)
    else:
        if ctx.scope is ScopeType.SCHOOL:
            raise AccessDenied("School workspace cannot view Trust-level identifiers.")
        resolve(session, ctx).require("trust_legal.view", None)  # TRUST-015: Trust-level authority

    stmt = select(InstitutionalIdentifier).where(
        InstitutionalIdentifier.organization_id == organization_id,
        InstitutionalIdentifier.scope_type == scope_type.value,
        InstitutionalIdentifier.school_id == school_id,
    )
    wanted = status.strip().upper() if status is not None else None
    if wanted is not None and wanted not in ("EXPIRED", "FUTURE"):
        stmt = stmt.where(InstitutionalIdentifier.status == wanted)
    rows = _annotate_identifiers(
        list(
            session.scalars(
                stmt.order_by(InstitutionalIdentifier.identifier_type, InstitutionalIdentifier.effective_from.desc())
            ).all()
        ),
        _today_for(session, organization_id, school_id),
    )
    if wanted is not None:
        rows = [r for r in rows if _status_matches(r, wanted)]
    return rows


def create_institutional_identifier(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    *,
    scope_type: ScopeType = ScopeType.SCHOOL,
    school_id: int | None,
    identifier_type: str,
    identifier_value: str,
    issuing_authority: str,
    jurisdiction: str | None = None,
    effective_from: date,
    effective_to: date | None = None,
    change_reason: str,
    sensitivity: str | None = None,
) -> InstitutionalIdentifier:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    if scope_type is ScopeType.SCHOOL:
        if school_id is None:
            raise InvalidInput("school_id is required.")
        _enforce_school_ctx(ctx, school_id)
        resolve(session, ctx).require("school_regulatory.manage", school_id)
        _require_school(session, organization_id, school_id, require_active=True)
    else:
        if ctx.scope is ScopeType.SCHOOL:
            raise AccessDenied("School workspace cannot manage Trust identifiers.")
        resolve(session, ctx).require("trust_legal.manage", None)  # TRUST-015: Trust-level authority

    clean_type = identifier_type.strip().upper()
    if clean_type not in IDENTIFIER_TYPES:
        raise InvalidInput("Invalid identifier_type.")
    clean_val = identifier_value.strip()
    clean_sensitivity = (sensitivity or "").strip().upper() or None
    if clean_sensitivity is not None:
        if clean_type != "OTHER_INSTITUTIONAL":
            raise InvalidInput("Only an other institutional identifier can be classified.")
        if clean_sensitivity not in ("PUBLIC", "SENSITIVE"):
            raise InvalidInput("sensitivity must be PUBLIC or SENSITIVE.")
    if scope_type is ScopeType.TENANT:
        # The registration number has one source, the legal-entity profile (TRUST-015).
        if clean_type == "TRUST_REG_NO":
            raise InvalidInput("Record the registration number in the legal entity profile.")
        from app.legal_entity.service import normalise_identifier

        clean_val = normalise_identifier(clean_type, clean_val) if clean_val else clean_val
    clean_auth = issuing_authority.strip()
    clean_reason = change_reason.strip()
    if not clean_val or not clean_auth or not clean_reason:
        raise InvalidInput("identifier_value, issuing_authority, and change_reason are required.")
    if effective_to is not None and effective_to <= effective_from:
        raise InvalidInput("effective_to must be after effective_from.")

    scope_key = 0 if scope_type is ScopeType.TENANT else int(school_id or 0)
    peers = session.scalars(
        select(InstitutionalIdentifier)
        .where(
            InstitutionalIdentifier.organization_id == organization_id,
            InstitutionalIdentifier.scope_key == scope_key,
            InstitutionalIdentifier.identifier_type == clean_type,
            InstitutionalIdentifier.identifier_value == clean_val,
            InstitutionalIdentifier.status == "ACTIVE",
        )
        .with_for_update()
    ).all()
    for peer in peers:
        if _intervals_overlap(peer.effective_from, peer.effective_to, effective_from, effective_to):
            raise Conflict("An active identifier with this type and value already covers an overlapping period.")

    row = InstitutionalIdentifier(
        organization_id=organization_id,
        scope_type=scope_type.value,
        school_id=school_id,
        identifier_type=clean_type,
        identifier_value=clean_val,
        sensitivity=clean_sensitivity,
        issuing_authority=clean_auth,
        jurisdiction=jurisdiction.strip() if jurisdiction else None,
        verification_status="INSTITUTION_PROVIDED",
        effective_from=effective_from,
        effective_to=effective_to,
        status="ACTIVE",
        change_reason=clean_reason,
        created_by_user_id=ctx.actor_user_id,
    )
    session.add(row)
    session.flush()
    tenant_event(
        session,
        ctx,
        "institutional_identifier.created",
        row,
        changes={"identifier_type": clean_type, "school_id": school_id, "sensitivity": clean_sensitivity},
    )
    return row


def _authorize_identifier_target(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int | None, permission: str
) -> None:
    """Authorize against the route's scope before any record lookup, so an unauthorized
    caller cannot distinguish an existing identifier from a missing one (F-40)."""
    if school_id is not None:
        _enforce_school_ctx(ctx, school_id)
        resolve(session, ctx).require(permission, school_id)
        _require_school(session, organization_id, school_id, require_active=True)
    else:
        if ctx.scope is ScopeType.SCHOOL:
            raise AccessDenied("School workspace cannot manage Trust identifiers.")
        resolve(session, ctx).require(permission.replace("school_regulatory.", "trust_legal."), None)


def _lock_identifier(
    session: Session, organization_id: int, identifier_id: int, school_id: int | None
) -> InstitutionalIdentifier:
    stmt = select(InstitutionalIdentifier).where(
        InstitutionalIdentifier.organization_id == organization_id,
        InstitutionalIdentifier.id == identifier_id,
    )
    if school_id is None:
        stmt = stmt.where(
            InstitutionalIdentifier.scope_type == ScopeType.TENANT.value,
            InstitutionalIdentifier.school_id.is_(None),
        )
    else:
        stmt = stmt.where(
            InstitutionalIdentifier.scope_type == ScopeType.SCHOOL.value,
            InstitutionalIdentifier.school_id == school_id,
        )
    row = session.scalar(stmt.with_for_update())
    if row is None:
        raise NotFound("Institutional identifier not found.")
    return row


def _today_for(session: Session, organization_id: int, school_id: int | None) -> date:
    tz = None
    if school_id is not None:
        tz = _require_school(session, organization_id, school_id, require_active=False).timezone
    if tz is None:
        from app.organizations.models import Organization

        org = session.get(Organization, organization_id)
        tz = getattr(org, "timezone", None)
    return local_date_for_timezone(tz or "Asia/Kolkata")


def _status_matches(row, wanted: str) -> bool:
    """EXPIRED and FUTURE match derived applicability; ACTIVE excludes records past their
    validity, so an expired record is never presented as current (F-25)."""
    if wanted in ("EXPIRED", "FUTURE"):
        return row.effective_status == wanted or row.status == wanted
    if wanted == "ACTIVE":
        return row.status == "ACTIVE" and row.effective_status not in ("EXPIRED", "RENEWED")
    if wanted == "RENEWED":
        return row.status == wanted or row.effective_status == wanted
    return row.status == wanted


def _annotate_identifiers(rows, today: date):
    for row in rows:
        row.effective_status = identifier_effective_status(row, today)
    return rows


def _annotate_affiliations(rows, today: date):
    for row in rows:
        row.effective_status = affiliation_effective_status(row, today)
    return rows


def identifier_effective_status(row: InstitutionalIdentifier, today: date) -> str:
    """Derived applicability. ``effective_to`` is exclusive (half-open), so an identifier
    whose ``effective_to`` is on or before today no longer applies (F-25)."""
    if row.status != "ACTIVE":
        return row.status
    if row.effective_to is not None and row.effective_to <= today:
        return "EXPIRED"
    if row.effective_from > today:
        return "FUTURE"
    return "ACTIVE"


def verify_institutional_identifier(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    identifier_id: int,
    *,
    school_id: int | None = None,
    expected_row_version: int,
    verification_status: str,
    verification_notes: str | None = None,
) -> InstitutionalIdentifier:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _authorize_identifier_target(session, ctx, organization_id, school_id, "school_regulatory.verify")
    clean_vs = verification_status.strip().upper()
    if clean_vs not in VERIFICATION_STATUSES:
        raise InvalidInput("Invalid verification_status.")
    row = _lock_identifier(session, organization_id, identifier_id, school_id)
    if row.row_version != expected_row_version:
        raise Conflict("Institutional identifier was modified concurrently.")
    if row.status != "ACTIVE":
        raise Conflict("Retired or historical institutional identifiers cannot be verified.")
    if identifier_effective_status(row, _today_for(session, organization_id, school_id)) == "EXPIRED":
        raise Conflict("Expired institutional identifiers cannot be verified.")

    row.verification_status = clean_vs
    row.verification_notes = verification_notes.strip() if verification_notes else None
    row.verified_by_user_id = ctx.actor_user_id
    row.verified_at = _utcnow()
    row.row_version += 1
    session.flush()
    tenant_event(
        session,
        ctx,
        "institutional_identifier.verified",
        row,
        changes={"verification_status": clean_vs},
    )
    return row


def retire_institutional_identifier(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    identifier_id: int,
    *,
    school_id: int | None = None,
    expected_row_version: int,
    change_reason: str,
) -> InstitutionalIdentifier:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _authorize_identifier_target(session, ctx, organization_id, school_id, "school_regulatory.manage")
    clean_reason = change_reason.strip()
    if not clean_reason:
        raise InvalidInput("change_reason is required.")
    row = _lock_identifier(session, organization_id, identifier_id, school_id)
    if row.row_version != expected_row_version:
        raise Conflict("Institutional identifier was modified concurrently.")
    if row.status == "RETIRED":
        raise Conflict("Institutional identifier is already retired.")

    row.status = "RETIRED"
    row.change_reason = clean_reason
    row.row_version += 1
    session.flush()
    tenant_event(
        session,
        ctx,
        "institutional_identifier.retired",
        row,
        changes={"status": "RETIRED"},
    )
    return row


# ── SCH-022: Board Affiliation & Recognition History ────────────────────────────────────────


def list_school_affiliations(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    *,
    record_kind: str | None = None,
    status: str | None = None,
) -> list[SchoolAffiliation]:
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("school_regulatory.view", school_id)
    _require_school(session, organization_id, school_id, require_active=False)

    stmt = select(SchoolAffiliation).where(
        SchoolAffiliation.organization_id == organization_id,
        SchoolAffiliation.school_id == school_id,
    )
    if record_kind is not None:
        stmt = stmt.where(SchoolAffiliation.record_kind == record_kind.strip().upper())
    wanted = status.strip().upper() if status is not None else None
    rows = _annotate_affiliations(
        list(
            session.scalars(
                stmt.order_by(SchoolAffiliation.effective_from.desc(), SchoolAffiliation.id.desc())
            ).all()
        ),
        _today_for(session, organization_id, school_id),
    )
    if wanted is not None:
        # EXPIRED/FUTURE are matched on derived applicability, so an ACTIVE record past
        # valid_until is listed as EXPIRED and never as currently ACTIVE (F-25).
        rows = [r for r in rows if _status_matches(r, wanted)]
    return rows


def create_school_affiliation(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    *,
    record_kind: str,
    academic_board_id: int | None = None,
    authority_name: str,
    affiliation_number: str,
    category: str | None = None,
    applicable_levels: list[str] | None = None,
    effective_from: date,
    valid_until: date | None = None,
    renewal_due_on: date | None = None,
    conditions_text: str | None = None,
    supporting_doc_ref: str | None = None,
    change_reason: str,
) -> SchoolAffiliation:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("school_regulatory.manage", school_id)
    _require_school(session, organization_id, school_id, require_active=True)

    clean_kind = record_kind.strip().upper()
    if clean_kind not in AFFILIATION_KINDS:
        raise InvalidInput("record_kind must be AFFILIATION or RECOGNITION.")
    clean_auth = authority_name.strip()
    clean_num = affiliation_number.strip()
    clean_reason = change_reason.strip()
    if not clean_auth or not clean_num or not clean_reason:
        raise InvalidInput("authority_name, affiliation_number, and change_reason are required.")
    if valid_until is not None and valid_until < effective_from:
        raise InvalidInput("valid_until must be on or after effective_from.")
    if academic_board_id is not None:
        board = session.get(AcademicBoard, academic_board_id)
        if board is None:
            raise NotFound("Referenced academic board not found.")

    if supporting_doc_ref and supporting_doc_ref.strip():
        raise InvalidInput(
            "Arbitrary supporting_doc_ref is deprecated; attach validated documents via institutional document links."
        )
    row = SchoolAffiliation(
        organization_id=organization_id,
        school_id=school_id,
        record_kind=clean_kind,
        academic_board_id=academic_board_id,
        authority_name=clean_auth,
        affiliation_number=clean_num,
        category=category.strip() if category else None,
        applicable_levels_json=applicable_levels,
        effective_from=effective_from,
        valid_until=valid_until,
        renewal_due_on=renewal_due_on,
        conditions_text=conditions_text.strip() if conditions_text else None,
        supporting_doc_ref=supporting_doc_ref.strip() if supporting_doc_ref else None,
        verification_status="INSTITUTION_PROVIDED",
        status="DRAFT",
        change_reason=clean_reason,
        created_by_user_id=ctx.actor_user_id,
    )
    session.add(row)
    session.flush()
    tenant_event(
        session,
        ctx,
        "school_affiliation.created",
        row,
        changes={"record_kind": clean_kind, "authority_name": clean_auth},
    )
    return row


def activate_school_affiliation(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    affiliation_id: int,
    *,
    expected_row_version: int,
) -> SchoolAffiliation:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("school_regulatory.manage", school_id)
    _require_school(session, organization_id, school_id, require_active=True)

    row = session.scalar(
        select(SchoolAffiliation)
        .where(
            SchoolAffiliation.organization_id == organization_id,
            SchoolAffiliation.school_id == school_id,
            SchoolAffiliation.id == affiliation_id,
        )
        .with_for_update()
    )
    if row is None:
        raise NotFound("School affiliation record not found.")
    if row.row_version != expected_row_version:
        raise Conflict("School affiliation record was modified concurrently.")
    if row.status != "DRAFT":
        raise Conflict("Only DRAFT affiliation records can be activated.")

    # A renewal draft names its predecessor through predecessor.superseded_by_id. The
    # predecessor keeps its recorded dates (history is never rewritten) and becomes
    # RENEWED only when its successor is activated (F-25).
    predecessor = session.scalar(
        select(SchoolAffiliation)
        .where(
            SchoolAffiliation.organization_id == organization_id,
            SchoolAffiliation.school_id == school_id,
            SchoolAffiliation.superseded_by_id == row.id,
        )
        .with_for_update()
    )
    if predecessor is not None and predecessor.status not in ("ACTIVE", "EXPIRED"):
        raise Conflict("The affiliation record being renewed is no longer active.")
    peers = session.scalars(
        select(SchoolAffiliation)
        .where(
            SchoolAffiliation.organization_id == organization_id,
            SchoolAffiliation.school_id == school_id,
            SchoolAffiliation.record_kind == row.record_kind,
            SchoolAffiliation.authority_name == row.authority_name,
            SchoolAffiliation.affiliation_number == row.affiliation_number,
            SchoolAffiliation.status == "ACTIVE",
            SchoolAffiliation.id != row.id,
        )
        .with_for_update()
    ).all()
    for peer in peers:
        if predecessor is not None and peer.id == predecessor.id:
            continue
        if _closed_overlap(peer.effective_from, peer.valid_until, row.effective_from, row.valid_until):
            raise Conflict("An active affiliation record with this authority and number overlaps this period.")

    row.status = "ACTIVE"
    row.row_version += 1
    # D-03: a future-dated renewal leaves the predecessor current until it takes effect
    # (affiliation_effective_status derives RENEWED from that date on).
    if predecessor is not None and row.effective_from <= _today_for(session, organization_id, school_id):
        predecessor.status = "RENEWED"
        predecessor.row_version += 1
    session.flush()
    tenant_event(
        session,
        ctx,
        "school_affiliation.activated",
        row,
        changes={"status": "ACTIVE"},
    )
    return row


def renew_school_affiliation(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    affiliation_id: int,
    *,
    expected_row_version: int,
    effective_from: date,
    valid_until: date | None = None,
    renewal_due_on: date | None = None,
    conditions_text: str | None = None,
    supporting_doc_ref: str | None = None,
    change_reason: str,
) -> SchoolAffiliation:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("school_regulatory.manage", school_id)
    _require_school(session, organization_id, school_id, require_active=True)

    if supporting_doc_ref and supporting_doc_ref.strip():
        raise InvalidInput(
            "Arbitrary supporting_doc_ref is deprecated; attach validated documents via institutional document links."
        )
    old = session.scalar(
        select(SchoolAffiliation)
        .where(
            SchoolAffiliation.organization_id == organization_id,
            SchoolAffiliation.school_id == school_id,
            SchoolAffiliation.id == affiliation_id,
        )
        .with_for_update()
    )
    if old is None:
        raise NotFound("School affiliation record not found.")
    if old.row_version != expected_row_version:
        raise Conflict("School affiliation record was modified concurrently.")
    if old.status not in ("ACTIVE", "EXPIRED"):
        raise Conflict("Only ACTIVE or EXPIRED affiliation records can be renewed.")
    if old.superseded_by_id is not None:
        prior_successor = session.scalar(
            select(SchoolAffiliation.status).where(
                SchoolAffiliation.organization_id == organization_id,
                SchoolAffiliation.school_id == school_id,
                SchoolAffiliation.id == old.superseded_by_id,
            )
        )
        # A withdrawn (retired) renewal draft does not block a fresh renewal.
        if prior_successor != "RETIRED":
            raise Conflict("A renewal of this affiliation record already exists.")
    if valid_until is not None and valid_until < effective_from:
        raise InvalidInput("valid_until must be on or after effective_from.")
    if effective_from <= old.effective_from:
        raise InvalidInput("A renewal must start after the renewed record's effective_from.")
    clean_reason = change_reason.strip()
    if not clean_reason:
        raise InvalidInput("change_reason is required.")

    # The renewal is a DRAFT: it passes the ordinary activation overlap check and may be
    # verified before activation. Legacy free-text supporting_doc_ref is never carried
    # forward as evidence (F-29); evidence attaches through document links.
    new_row = SchoolAffiliation(
        organization_id=organization_id,
        school_id=school_id,
        record_kind=old.record_kind,
        academic_board_id=old.academic_board_id,
        authority_name=old.authority_name,
        affiliation_number=old.affiliation_number,
        category=old.category,
        applicable_levels_json=old.applicable_levels_json,
        effective_from=effective_from,
        valid_until=valid_until,
        renewal_due_on=renewal_due_on,
        conditions_text=conditions_text.strip() if conditions_text else old.conditions_text,
        supporting_doc_ref=None,
        verification_status="INSTITUTION_PROVIDED",
        status="DRAFT",
        change_reason=clean_reason,
        created_by_user_id=ctx.actor_user_id,
    )
    session.add(new_row)
    session.flush()
    old.superseded_by_id = new_row.id
    old.row_version += 1
    session.flush()
    tenant_event(
        session,
        ctx,
        "school_affiliation.renewal_drafted",
        new_row,
        changes={"prior_affiliation_id": old.id, "effective_from": effective_from.isoformat()},
    )
    return new_row


def affiliation_effective_status(row: SchoolAffiliation, today: date) -> str:
    """Derived applicability. ``valid_until`` is inclusive; an ACTIVE record past it is
    EXPIRED for every current-compliance purpose without a background job (F-25)."""
    if row.status == "ACTIVE":
        if row.superseded_by_id is not None:
            successor = object_session(row).get(SchoolAffiliation, row.superseded_by_id)
            if successor is not None and successor.status == "ACTIVE" and successor.effective_from <= today:
                return "RENEWED"
        if row.valid_until is not None and row.valid_until < today:
            return "EXPIRED"
        if row.effective_from > today:
            return "FUTURE"
    return row.status


def verify_school_affiliation(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    affiliation_id: int,
    *,
    expected_row_version: int,
    verification_status: str,
) -> SchoolAffiliation:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("school_regulatory.verify", school_id)
    _require_school(session, organization_id, school_id, require_active=True)

    row = session.scalar(
        select(SchoolAffiliation)
        .where(
            SchoolAffiliation.organization_id == organization_id,
            SchoolAffiliation.school_id == school_id,
            SchoolAffiliation.id == affiliation_id,
        )
        .with_for_update()
    )
    if row is None:
        raise NotFound("School affiliation record not found.")
    if row.row_version != expected_row_version:
        raise Conflict("School affiliation record was modified concurrently.")
    if row.status not in ("DRAFT", "ACTIVE"):
        raise Conflict("Retired, renewed, or expired affiliation records cannot be verified.")
    today = _today_for(session, organization_id, school_id)
    if row.valid_until is not None and row.valid_until < today:
        raise Conflict("Expired affiliation records cannot be verified.")
    clean_vs = verification_status.strip().upper()
    if clean_vs not in VERIFICATION_STATUSES:
        raise InvalidInput("Invalid verification_status.")

    row.verification_status = clean_vs
    row.verified_by_user_id = ctx.actor_user_id
    row.verified_at = _utcnow()
    row.row_version += 1
    session.flush()
    tenant_event(
        session,
        ctx,
        "school_affiliation.verified",
        row,
        changes={"verification_status": clean_vs},
    )
    return row


def retire_school_affiliation(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    affiliation_id: int,
    *,
    expected_row_version: int,
    change_reason: str,
) -> SchoolAffiliation:
    """Retirement ends a record's use; it is allowed for DRAFT, ACTIVE (including derived
    expired) and EXPIRED records. Verification guards do not apply here (NR-06)."""
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("school_regulatory.manage", school_id)
    _require_school(session, organization_id, school_id, require_active=True)
    clean_reason = change_reason.strip()
    if not clean_reason:
        raise InvalidInput("change_reason is required.")

    row = session.scalar(
        select(SchoolAffiliation)
        .where(
            SchoolAffiliation.organization_id == organization_id,
            SchoolAffiliation.school_id == school_id,
            SchoolAffiliation.id == affiliation_id,
        )
        .with_for_update()
    )
    if row is None:
        raise NotFound("School affiliation record not found.")
    if row.row_version != expected_row_version:
        raise Conflict("School affiliation record was modified concurrently.")
    if row.status == "RETIRED":
        raise Conflict("School affiliation record is already retired.")
    if affiliation_effective_status(row, _today_for(session, organization_id, school_id)) == "RENEWED":
        raise Conflict("A renewed affiliation record is historical and cannot be retired.")

    row.status = "RETIRED"
    row.change_reason = clean_reason
    row.row_version += 1
    session.flush()
    tenant_event(
        session,
        ctx,
        "school_affiliation.retired",
        row,
        changes={"status": "RETIRED"},
    )
    return row


# ── SCH-028: Shared Institutional Bodies & Appointments ─────────────────────────────────────


def list_institutional_bodies(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    *,
    scope_type: ScopeType = ScopeType.SCHOOL,
    school_id: int | None = None,
    status: str | None = None,
) -> list[InstitutionalBody]:
    if scope_type is ScopeType.SCHOOL:
        if school_id is None:
            raise InvalidInput("school_id is required.")
        _enforce_school_ctx(ctx, school_id)
        resolve(session, ctx).require("committee.view", school_id)
        _require_school(session, organization_id, school_id, require_active=False)
    else:
        if ctx.scope is ScopeType.SCHOOL:
            raise AccessDenied("School workspace cannot view Trust bodies.")
        resolve(session, ctx).require("committee.view", None)

    stmt = select(InstitutionalBody).where(
        InstitutionalBody.organization_id == organization_id,
        InstitutionalBody.scope_type == scope_type.value,
        InstitutionalBody.school_id == school_id,
    )
    if status is not None:
        stmt = stmt.where(InstitutionalBody.status == status.strip().upper())
    return list(session.scalars(stmt.order_by(InstitutionalBody.name, InstitutionalBody.id)).all())


def create_institutional_body(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    *,
    scope_type: ScopeType = ScopeType.SCHOOL,
    school_id: int | None,
    body_code: str,
    name: str,
    body_type: str,
    description: str | None = None,
) -> InstitutionalBody:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    if scope_type is ScopeType.SCHOOL:
        if school_id is None:
            raise InvalidInput("school_id is required.")
        _enforce_school_ctx(ctx, school_id)
        resolve(session, ctx).require("committee.manage", school_id)
        _require_school(session, organization_id, school_id, require_active=True)
    else:
        if ctx.scope is ScopeType.SCHOOL:
            raise AccessDenied("School workspace cannot manage Trust bodies.")
        resolve(session, ctx).require("committee.manage", None)

    clean_code = body_code.strip().upper()
    clean_name = name.strip()
    clean_type = body_type.strip().upper()
    if not clean_code or not clean_name:
        raise InvalidInput("body_code and name are required.")
    if clean_type not in BODY_TYPES:
        raise InvalidInput("Invalid body_type.")

    scope_key = 0 if scope_type is ScopeType.TENANT else int(school_id or 0)
    dup = session.scalar(
        select(InstitutionalBody.id).where(
            InstitutionalBody.organization_id == organization_id,
            InstitutionalBody.scope_key == scope_key,
            InstitutionalBody.body_code == clean_code,
        )
    )
    if dup is not None:
        raise Conflict("body_code already exists in this scope.")

    row = InstitutionalBody(
        organization_id=organization_id,
        scope_type=scope_type.value,
        school_id=school_id,
        body_code=clean_code,
        name=clean_name,
        body_type=clean_type,
        description=description.strip() if description else None,
        status="ACTIVE",
        created_by_user_id=ctx.actor_user_id,
    )
    session.add(row)
    session.flush()
    tenant_event(
        session,
        ctx,
        "institutional_body.created",
        row,
        changes={"body_code": clean_code, "body_type": clean_type, "school_id": school_id},
    )
    return row


def update_institutional_body(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    body_id: int,
    *,
    school_id: int | None = None,
    expected_row_version: int,
    name: str | None = None,
    description: str | None = None,
    status: str | None = None,
) -> InstitutionalBody:
    # Authorize against the route's School before lookup and bind the body to that
    # School, so a School route cannot reach a Trust or sibling-School body (F-40).
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    if school_id is not None:
        _enforce_school_ctx(ctx, school_id)
        resolve(session, ctx).require("committee.manage", school_id)
        _require_school(session, organization_id, school_id, require_active=True)
    else:
        if ctx.scope is ScopeType.SCHOOL:
            raise AccessDenied("School workspace cannot manage Trust bodies.")
        resolve(session, ctx).require("committee.manage", None)
    stmt = select(InstitutionalBody).where(
        InstitutionalBody.organization_id == organization_id,
        InstitutionalBody.id == body_id,
    )
    stmt = (
        stmt.where(InstitutionalBody.school_id == school_id)
        if school_id is not None
        else stmt.where(InstitutionalBody.school_id.is_(None))
    )
    row = session.scalar(stmt.with_for_update())
    if row is None:
        raise NotFound("Institutional body not found.")
    if row.row_version != expected_row_version:
        raise Conflict("Institutional body was modified concurrently.")

    if name is not None:
        if not name.strip():
            raise InvalidInput("name cannot be blank.")
        row.name = name.strip()
    if description is not None:
        row.description = description.strip() or None
    if status is not None:
        clean_st = status.strip().upper()
        if clean_st not in BODY_STATUSES:
            raise InvalidInput("Invalid body status.")
        row.status = clean_st
    row.row_version += 1
    session.flush()
    tenant_event(
        session,
        ctx,
        "institutional_body.updated",
        row,
        changes={"status": row.status},
    )
    return row


def list_institutional_people(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    *,
    school_id: int,
) -> list[InstitutionalPerson]:
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("committee.view", school_id)
    _require_school(session, organization_id, school_id, require_active=False)

    return list(
        session.scalars(
            select(InstitutionalPerson)
            .where(
                InstitutionalPerson.organization_id == organization_id,
                InstitutionalPerson.scope_type == ScopeType.SCHOOL.value,
                InstitutionalPerson.school_id == school_id,
            )
            .order_by(InstitutionalPerson.full_name, InstitutionalPerson.id)
        ).all()
    )


def create_institutional_person(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    *,
    school_id: int,
    person_type: str,
    membership_id: int | None = None,
    full_name: str,
    contact_email: str | None = None,
    contact_phone: str | None = None,
    notes: str | None = None,
) -> InstitutionalPerson:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    access = resolve(session, ctx)
    access.require("committee.manage", school_id)
    _require_school(session, organization_id, school_id, require_active=True)

    clean_pt = person_type.strip().upper()
    if clean_pt not in PERSON_TYPES:
        raise InvalidInput("person_type must be INSTITUTIONAL_MEMBER or EXTERNAL_PERSON.")
    clean_name = full_name.strip()
    if not clean_name:
        raise InvalidInput("full_name is required.")

    if clean_pt == "INSTITUTIONAL_MEMBER":
        if membership_id is None:
            raise InvalidInput("membership_id is required for INSTITUTIONAL_MEMBER.")
        member = session.scalar(
            select(OrganizationMembership).where(
                OrganizationMembership.organization_id == organization_id,
                OrganizationMembership.id == membership_id,
            )
        )
        if member is None:
            raise NotFound("Organization membership not found.")
        if member.membership_status != ORG_ACTIVE:
            raise InvalidInput("Inactive organization membership cannot be referenced.")
        eligible_in_school = session.scalar(
            select(RoleAssignment.id).where(
                RoleAssignment.organization_id == organization_id,
                RoleAssignment.membership_id == membership_id,
                RoleAssignment.status == "ACTIVE",
                *assignment_in_force(current_marks(session)),
                (RoleAssignment.scope_type == ScopeType.TENANT.value)
                | ((RoleAssignment.scope_type == ScopeType.SCHOOL.value) & (RoleAssignment.school_id == school_id)),
            ).limit(1)
        )
        if eligible_in_school is None:
            raise AccessDenied("Member does not belong to this School.")
    else:
        if membership_id is not None:
            raise InvalidInput("EXTERNAL_PERSON must not specify membership_id.")

    row = InstitutionalPerson(
        organization_id=organization_id,
        scope_type=ScopeType.SCHOOL.value,
        school_id=school_id,
        person_type=clean_pt,
        membership_id=membership_id,
        full_name=clean_name,
        contact_email=contact_email.strip() if contact_email else None,
        contact_phone=contact_phone.strip() if contact_phone else None,
        notes=notes.strip() if notes else None,
        status="ACTIVE",
    )
    session.add(row)
    session.flush()
    # Audit omits personal contact details (email/phone).
    tenant_event(
        session,
        ctx,
        "institutional_person.created",
        row,
        changes={"person_type": clean_pt, "membership_id": membership_id},
    )
    return row


def list_appointments(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    body_id: int,
    *,
    school_id: int,
    status: str | None = None,
) -> list[InstitutionalAppointment]:
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("committee.view", school_id)
    _require_school(session, organization_id, school_id, require_active=False)

    body = session.scalar(
        select(InstitutionalBody).where(
            InstitutionalBody.organization_id == organization_id,
            InstitutionalBody.id == body_id,
            InstitutionalBody.school_id == school_id,
        )
    )
    if body is None:
        raise NotFound("Institutional body not found.")

    stmt = select(InstitutionalAppointment).where(
        InstitutionalAppointment.organization_id == organization_id,
        InstitutionalAppointment.body_id == body_id,
    )
    if status is not None:
        stmt = stmt.where(InstitutionalAppointment.status == status.strip().upper())
    return list(
        session.scalars(
            stmt.order_by(InstitutionalAppointment.effective_from.desc(), InstitutionalAppointment.id.desc())
        ).all()
    )


def create_appointment(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    body_id: int,
    *,
    school_id: int,
    person_id: int,
    designation: str,
    is_office_bearer: bool = False,
    appointed_on: date,
    effective_from: date,
    effective_to: date | None = None,
    tenure_label: str | None = None,
    supporting_doc_ref: str | None = None,
) -> InstitutionalAppointment:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    access = resolve(session, ctx)
    access.require("committee.manage", school_id)
    _require_school(session, organization_id, school_id, require_active=True)

    body = session.scalar(
        select(InstitutionalBody)
        .where(
            InstitutionalBody.organization_id == organization_id,
            InstitutionalBody.id == body_id,
            InstitutionalBody.school_id == school_id,
        )
        .with_for_update()
    )
    if body is None:
        raise NotFound("Institutional body not found.")
    if body.status != "ACTIVE":
        raise Conflict("Cannot appoint members to an inactive or retired body.")

    person = session.scalar(
        select(InstitutionalPerson).where(
            InstitutionalPerson.organization_id == organization_id,
            InstitutionalPerson.id == person_id,
        )
    )
    if (
        person is None
        or (person.scope_type == ScopeType.SCHOOL.value and person.school_id != school_id)
        or (person.scope_type == ScopeType.TENANT.value and "committee.manage" not in access.tenant)
    ):
        raise NotFound("Institutional person not found.")
    if person.status != "ACTIVE":
        raise InvalidInput("Inactive person cannot be appointed.")

    clean_desig = designation.strip()
    if not clean_desig:
        raise InvalidInput("designation is required.")
    if effective_to is not None and effective_to < effective_from:
        raise InvalidInput("effective_to must be on or after effective_from.")

    peers = session.scalars(
        select(InstitutionalAppointment)
        .where(
            InstitutionalAppointment.organization_id == organization_id,
            InstitutionalAppointment.body_id == body_id,
            InstitutionalAppointment.person_id == person_id,
            InstitutionalAppointment.designation == clean_desig,
            InstitutionalAppointment.status == "ACTIVE",
        )
        .with_for_update()
    ).all()
    for peer in peers:
        if _closed_overlap(peer.effective_from, peer.effective_to, effective_from, effective_to):
            raise Conflict("An active appointment already exists for this person and designation in this period.")

    if supporting_doc_ref and supporting_doc_ref.strip():
        raise InvalidInput(
            "Arbitrary supporting_doc_ref is deprecated; attach validated documents via institutional document links."
        )
    row = InstitutionalAppointment(
        organization_id=organization_id,
        body_id=body_id,
        person_id=person_id,
        designation=clean_desig,
        is_office_bearer=is_office_bearer,
        appointed_on=appointed_on,
        effective_from=effective_from,
        effective_to=effective_to,
        tenure_label=tenure_label.strip() if tenure_label else None,
        supporting_doc_ref=supporting_doc_ref.strip() if supporting_doc_ref else None,
        status="ACTIVE",
        created_by_user_id=ctx.actor_user_id,
    )
    session.add(row)
    session.flush()
    tenant_event(
        session,
        ctx,
        "institutional_appointment.created",
        row,
        changes={"body_id": body_id, "person_id": person_id, "designation": clean_desig},
    )
    return row


def end_appointment(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    body_id: int,
    appointment_id: int,
    *,
    school_id: int,
    expected_row_version: int,
    effective_to: date,
    end_reason: str,
) -> InstitutionalAppointment:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    access = resolve(session, ctx)
    access.require("committee.manage", school_id)
    _require_school(session, organization_id, school_id, require_active=True)

    body = session.scalar(
        select(InstitutionalBody).where(
            InstitutionalBody.organization_id == organization_id,
            InstitutionalBody.id == body_id,
            InstitutionalBody.school_id == school_id,
        )
    )
    if body is None:
        raise NotFound("Institutional body not found.")

    row = session.scalar(
        select(InstitutionalAppointment)
        .where(
            InstitutionalAppointment.organization_id == organization_id,
            InstitutionalAppointment.body_id == body_id,
            InstitutionalAppointment.id == appointment_id,
        )
        .with_for_update()
    )
    if row is None:
        raise NotFound("Appointment not found.")
    if row.row_version != expected_row_version:
        raise Conflict("Appointment was modified concurrently.")
    if row.status != "ACTIVE":
        raise Conflict("Only ACTIVE appointments can be ended.")
    if effective_to < row.effective_from:
        raise InvalidInput("effective_to must be on or after effective_from.")
    clean_reason = end_reason.strip()
    if not clean_reason:
        raise InvalidInput("end_reason is required.")

    row.status = "ENDED"
    row.effective_to = effective_to
    row.end_reason = clean_reason
    row.row_version += 1
    session.flush()
    tenant_event(
        session,
        ctx,
        "institutional_appointment.ended",
        row,
        changes={"status": "ENDED", "effective_to": effective_to.isoformat()},
    )
    return row
