"""SCH-029: configurable compliance document requirements and their satisfaction.

A requirement is defined by the Trust for every School, or by one School for itself. A School
definition never weakens a mandatory Trust one. A requirement is satisfied only by a School document
explicitly associated with it; sharing a category is never enough. Associations reuse the
institutional document link and are ended, never deleted.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.audit.events import tenant_event
from app.authz.access import lock_organization, resolve
from app.authz.context import AuthContext, ScopeType
from app.documents.models import (
    DOCUMENT_CATEGORIES,
    REQUIREMENT_DESIGNATIONS,
    ComplianceRequirement,
    InstitutionalDocument,
    InstitutionalDocumentLink,
    InstitutionalDocumentVersion,
)
from app.documents.service import _school_local_today, compute_renewal_state, end_link
from app.documents.storage import require_consumable_version
from app.errors import AccessDenied, Conflict, InvalidInput, NotFound
from app.organizations.school_scope import enforce_school_context, require_school

MANAGE = "document_requirement.manage"
VIEW = "document.view"
_CODE = re.compile(r"^[A-Z0-9][A-Z0-9_]{1,39}$")
_KIND = "COMPLIANCE_REQUIREMENT"
# Best first: one satisfying document is enough, whatever else is associated.
_RANK = ("SATISFIED", "ATTENTION_REQUIRED", "UNVERIFIED", "EXPIRED", "MISSING")


def _authorize(session: Session, ctx: AuthContext, organization_id: int, school_id: int | None, code: str, *, active: bool):
    """A School definition is authorised for that School; a Trust definition at Trust level only."""
    if school_id is None:
        if ctx.scope is ScopeType.SCHOOL:
            raise AccessDenied("A School workspace cannot administer Trust requirements.")
        resolve(session, ctx).require(code, None)
        return
    enforce_school_context(ctx, school_id)
    resolve(session, ctx).require(code, school_id)
    require_school(session, organization_id, school_id, require_active=active)


def _today(session: Session, organization_id: int, school_id: int | None) -> date:
    if school_id is not None:
        return _school_local_today(session, organization_id, school_id)
    from app.governance.service import _today_for

    return _today_for(session, organization_id, None)


def _clean(value: str | None, label: str, limit: int, *, required: bool = False) -> str | None:
    text = (value or "").strip()
    if not text:
        if required:
            raise InvalidInput(f"{label} is required.")
        return None
    if len(text) > limit:
        raise InvalidInput(f"{label} is longer than {limit} characters.")
    return text


def _overlaps(a_from: date, a_to: date | None, b_from: date, b_to: date | None) -> bool:
    return (b_to is None or a_from <= b_to) and (a_to is None or b_from <= a_to)


def _rows(session: Session, organization_id: int, school_id: int | None, *, with_trust: bool) -> list[ComplianceRequirement]:
    scope = ComplianceRequirement.school_id.is_(None) if school_id is None else ComplianceRequirement.school_id == school_id
    if school_id is not None and with_trust:
        scope = or_(scope, ComplianceRequirement.school_id.is_(None))
    return list(
        session.scalars(
            select(ComplianceRequirement)
            .where(ComplianceRequirement.organization_id == organization_id, scope)
            .order_by(ComplianceRequirement.requirement_code, ComplianceRequirement.effective_from, ComplianceRequirement.id)
        ).all()
    )


def _requirement(session: Session, organization_id: int, school_id: int | None, requirement_id: int) -> ComplianceRequirement:
    """A definition owned by exactly this scope (a School never changes a Trust definition)."""
    row = session.scalar(
        select(ComplianceRequirement)
        .where(
            ComplianceRequirement.organization_id == organization_id,
            ComplianceRequirement.id == requirement_id,
            ComplianceRequirement.school_id.is_(None) if school_id is None else ComplianceRequirement.school_id == school_id,
        )
        .with_for_update()
    )
    if row is None:
        raise NotFound("Document requirement not found.")
    return row


def _guard_school_override(
    session: Session, organization_id: int, school_id: int, code: str, designation: str,
    starts: date, ends: date | None,
) -> None:
    trust = [
        r for r in _rows(session, organization_id, None, with_trust=False)
        if r.requirement_code == code and r.status == "ACTIVE" and _overlaps(starts, ends, r.effective_from, r.effective_to)
    ]
    if any(r.designation == "MANDATORY" for r in trust):
        raise Conflict("The Trust makes this requirement mandatory; a School cannot override it.")
    if designation == "NOT_APPLICABLE" and not trust:
        raise InvalidInput("Only a recommended Trust requirement can be marked not applicable.")


def create_requirement(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int | None,
    *,
    requirement_code: str,
    name: str,
    category: str,
    designation: str,
    verification_required: bool,
    effective_from: date,
    effective_to: date | None,
    change_reason: str,
    description: str | None = None,
    supersedes: ComplianceRequirement | None = None,
) -> ComplianceRequirement:
    """Record a draft. It applies to nothing until it is activated."""
    # Exclusive: requirement changes are rare, and overlap and override checks must not race.
    lock_organization(session, organization_id, exclusive=True)
    _authorize(session, ctx, organization_id, school_id, MANAGE, active=True)

    code = requirement_code.strip().upper()
    if not _CODE.match(code):
        raise InvalidInput("requirement_code must be 2 to 40 characters: letters, digits and underscores.")
    clean_category = category.strip().upper()
    if clean_category not in DOCUMENT_CATEGORIES:
        raise InvalidInput("Invalid document category.")
    clean_designation = designation.strip().upper()
    if clean_designation not in REQUIREMENT_DESIGNATIONS:
        raise InvalidInput("Invalid designation.")
    if clean_designation == "NOT_APPLICABLE" and school_id is None:
        raise InvalidInput("Only a School can mark a requirement not applicable.")
    if effective_to is not None and effective_to < effective_from:
        raise InvalidInput("effective_to must be on or after effective_from.")
    if school_id is not None:
        _guard_school_override(session, organization_id, school_id, code, clean_designation, effective_from, effective_to)

    row = ComplianceRequirement(
        organization_id=organization_id,
        school_id=school_id,
        requirement_code=code,
        name=_clean(name, "name", 160, required=True),
        description=_clean(description, "description", 500),
        category=clean_category,
        designation=clean_designation,
        verification_required=bool(verification_required),
        effective_from=effective_from,
        effective_to=effective_to,
        status="DRAFT",
        supersedes_id=supersedes.id if supersedes else None,
        change_reason=_clean(change_reason, "change_reason", 500, required=True),
        created_by_user_id=ctx.actor_user_id,
    )
    session.add(row)
    session.flush()
    tenant_event(
        session, ctx, "compliance_requirement.created", row,
        changes={"requirement_code": code, "designation": clean_designation, "supersedes_id": row.supersedes_id},
    )
    return row


def supersede_requirement(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int | None, requirement_id: int, **fields: Any
) -> ComplianceRequirement:
    """Draft the next definition of an active requirement. The present one applies until the new one starts."""
    lock_organization(session, organization_id, exclusive=True)
    _authorize(session, ctx, organization_id, school_id, MANAGE, active=True)
    old = _requirement(session, organization_id, school_id, requirement_id)
    if old.status != "ACTIVE":
        raise Conflict("Only an active requirement can be superseded.")
    if fields["effective_from"] <= old.effective_from:
        raise InvalidInput("The new definition must start after the present one.")
    return create_requirement(
        session, ctx, organization_id, school_id, requirement_code=old.requirement_code, supersedes=old, **fields
    )


def activate_requirement(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int | None, requirement_id: int,
    *, expected_row_version: int,
) -> ComplianceRequirement:
    lock_organization(session, organization_id, exclusive=True)
    _authorize(session, ctx, organization_id, school_id, MANAGE, active=True)
    row = _requirement(session, organization_id, school_id, requirement_id)
    if row.row_version != expected_row_version:
        raise Conflict("The requirement was modified concurrently.")
    if row.status != "DRAFT":
        raise Conflict("Only a draft requirement can be activated.")
    if school_id is not None:
        _guard_school_override(
            session, organization_id, school_id, row.requirement_code, row.designation,
            row.effective_from, row.effective_to,
        )
    previous = None
    if row.supersedes_id is not None:
        previous = _requirement(session, organization_id, school_id, row.supersedes_id)
        if previous.status == "ACTIVE":
            last_day = row.effective_from - timedelta(days=1)
            if previous.effective_to is None or previous.effective_to > last_day:
                previous.effective_to = last_day
                previous.row_version += 1
                session.flush()
    for other in _rows(session, organization_id, school_id, with_trust=False):
        if (
            other.id != row.id
            and other.requirement_code == row.requirement_code
            and other.status == "ACTIVE"
            and _overlaps(row.effective_from, row.effective_to, other.effective_from, other.effective_to)
        ):
            raise Conflict("An active requirement with this code already covers part of this period.")
    row.status = "ACTIVE"
    row.row_version += 1
    session.flush()
    tenant_event(
        session, ctx, "compliance_requirement.activated", row,
        changes={"supersedes_id": row.supersedes_id, "effective_from": row.effective_from},
    )
    if previous is not None:
        tenant_event(
            session, ctx, "compliance_requirement.superseded", previous,
            changes={"superseded_by_id": row.id, "effective_to": previous.effective_to},
        )
    return row


def retire_requirement(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int | None, requirement_id: int,
    *, expected_row_version: int, change_reason: str,
) -> ComplianceRequirement:
    """Stop applying a definition from now on. The row and its evidence history stay."""
    lock_organization(session, organization_id, exclusive=True)
    _authorize(session, ctx, organization_id, school_id, MANAGE, active=True)
    reason = _clean(change_reason, "change_reason", 500, required=True)
    row = _requirement(session, organization_id, school_id, requirement_id)
    if row.row_version != expected_row_version:
        raise Conflict("The requirement was modified concurrently.")
    if row.status == "RETIRED":
        raise Conflict("The requirement is already retired.")
    row.status = "RETIRED"
    row.row_version += 1
    session.flush()
    tenant_event(session, ctx, "compliance_requirement.retired", row, changes={"change_reason": reason})
    return row


def _state_of(row: ComplianceRequirement, today: date) -> str:
    if row.status != "ACTIVE":
        return row.status
    if row.effective_from > today:
        return "SCHEDULED"
    if row.effective_to is not None and row.effective_to < today:
        return "ENDED"
    return "IN_FORCE"


def list_requirements(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int | None
) -> list[dict[str, Any]]:
    """The definitions of one scope; a School also sees the Trust definitions it is subject to."""
    _authorize(session, ctx, organization_id, school_id, VIEW, active=False)
    today = _today(session, organization_id, school_id)
    return [
        {"row": row, "state": _state_of(row, today)}
        for row in _rows(session, organization_id, school_id, with_trust=True)
    ]


def _applicable(session: Session, organization_id: int, school_id: int, today: date) -> list[tuple[ComplianceRequirement, bool]]:
    """One definition per code in force today, with whether a School definition replaced a Trust one."""
    by_code: dict[str, dict[bool, ComplianceRequirement]] = {}
    for row in _rows(session, organization_id, school_id, with_trust=True):
        if _state_of(row, today) == "IN_FORCE":
            by_code.setdefault(row.requirement_code, {})[row.school_id is None] = row
    chosen = []
    for code in sorted(by_code):
        trust, own = by_code[code].get(True), by_code[code].get(False)
        if trust is not None and (own is None or trust.designation == "MANDATORY"):
            chosen.append((trust, False))
        else:
            chosen.append((own, trust is not None))
    return chosen


def _links(session: Session, organization_id: int, school_id: int, codes: set[str], *, include_removed: bool):
    """(link, requirement code) for this School's requirement associations."""
    stmt = (
        select(InstitutionalDocumentLink, ComplianceRequirement.requirement_code)
        .join(ComplianceRequirement, ComplianceRequirement.id == InstitutionalDocumentLink.requirement_id)
        .where(
            InstitutionalDocumentLink.organization_id == organization_id,
            InstitutionalDocumentLink.school_id == school_id,
            InstitutionalDocumentLink.resource_kind == _KIND,
            ComplianceRequirement.requirement_code.in_(codes),
        )
        .order_by(InstitutionalDocumentLink.id.desc())
    )
    if not include_removed:
        stmt = stmt.where(InstitutionalDocumentLink.removed_at.is_(None))
    return session.execute(stmt).all()


def _evaluate(session: Session, doc: InstitutionalDocument, requirement: ComplianceRequirement, today: date) -> dict[str, Any]:
    version = session.scalar(
        select(InstitutionalDocumentVersion).where(
            InstitutionalDocumentVersion.organization_id == doc.organization_id,
            InstitutionalDocumentVersion.document_id == doc.id,
            InstitutionalDocumentVersion.id == doc.current_version_id,
        )
    )
    reason = None
    if doc.status != "ACTIVE":
        reason = "The document is retired."
    elif doc.category != requirement.category:
        reason = "The document is now classified differently."
    elif version is None:
        reason = "The document holds no file."
    else:
        try:
            require_consumable_version(version.scan_status, purpose="compliance")
        except Conflict as error:  # includes scanning unavailable
            reason = str(error)
    if reason is None and doc.effective_from is not None and doc.effective_from > today:
        reason = "The document is not in effect yet."
    renewal = compute_renewal_state(doc, today)
    state = None
    if reason is None:
        if renewal == "EXPIRED":
            state = "EXPIRED"
        elif requirement.verification_required and doc.verification_status == "INSTITUTION_PROVIDED":
            state = "UNVERIFIED"
        elif renewal in ("RENEWAL_DUE", "UPCOMING_RENEWAL"):
            state = "ATTENTION_REQUIRED"
        else:
            state = "SATISFIED"
    return {
        "document_id": doc.id,
        "title": doc.title,
        "category": doc.category,
        "renewal_state": renewal,
        "verification_status": doc.verification_status,
        "scan_status": version.scan_status if version else None,
        "expiry_date": doc.expiry_date,
        "state": state,
        "ineligible_reason": reason,
    }


def school_compliance(session: Session, ctx: AuthContext, organization_id: int, school_id: int) -> dict[str, Any]:
    """What applies to this School today and whether it is met. Reusable by readiness reporting."""
    _authorize(session, ctx, organization_id, school_id, VIEW, active=False)
    today = _school_local_today(session, organization_id, school_id)
    chosen = _applicable(session, organization_id, school_id, today)
    links = _links(session, organization_id, school_id, {r.requirement_code for r, _ in chosen}, include_removed=False)
    documents = {
        d.id: d
        for d in session.scalars(
            select(InstitutionalDocument).where(
                InstitutionalDocument.organization_id == organization_id,
                InstitutionalDocument.school_id == school_id,
                InstitutionalDocument.id.in_({link.document_id for link, _ in links}),
            )
        ).all()
    }
    items = []
    for requirement, overrides_trust in chosen:
        evidence = []
        for link, code in links:
            if code == requirement.requirement_code and link.document_id in documents:
                evidence.append({"link_id": link.id, **_evaluate(session, documents[link.document_id], requirement, today)})
        if requirement.designation == "NOT_APPLICABLE":
            state = "NOT_APPLICABLE"
        else:
            state = min((e["state"] for e in evidence if e["state"]), key=_RANK.index, default="MISSING")
        items.append({"requirement": requirement, "overrides_trust": overrides_trust, "state": state, "evidence": evidence})
    return {"evaluated_on": today, "items": items}


def associate_evidence(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, requirement_id: int, *, document_id: int
) -> InstitutionalDocumentLink:
    lock_organization(session, organization_id, exclusive=True)  # no two identical associations
    _authorize(session, ctx, organization_id, school_id, "document.manage", active=True)
    resolve(session, ctx).require(VIEW, school_id)
    today = _school_local_today(session, organization_id, school_id)
    requirement = next(
        (r for r, _ in _applicable(session, organization_id, school_id, today) if r.id == requirement_id), None
    )
    if requirement is None:
        raise NotFound("No requirement applicable to this School today has this id.")
    if requirement.designation == "NOT_APPLICABLE":
        raise Conflict("This requirement does not apply to this School.")
    doc = session.scalar(
        select(InstitutionalDocument)
        .where(
            InstitutionalDocument.organization_id == organization_id,
            InstitutionalDocument.scope_type == ScopeType.SCHOOL.value,
            InstitutionalDocument.school_id == school_id,
            InstitutionalDocument.id == document_id,
        )
        .with_for_update(read=True)
    )
    if doc is None:
        raise NotFound("Document not found in this School.")
    if doc.status != "ACTIVE":
        raise Conflict("Only ACTIVE documents can be associated.")
    if doc.category != requirement.category:
        raise Conflict("The document's category does not match this requirement.")
    ineligible = _evaluate(session, doc, requirement, today)
    if ineligible["scan_status"] is None:
        raise Conflict("This document has no usable file.")
    # The same scan gate as every other evidence link: unscanned is refused where scanning is enforced.
    require_consumable_version(ineligible["scan_status"], purpose="evidence linking")
    if any(
        link.document_id == doc.id
        for link, _ in _links(session, organization_id, school_id, {requirement.requirement_code}, include_removed=False)
    ):
        raise Conflict("This document is already associated with the requirement.")
    link = InstitutionalDocumentLink(
        organization_id=organization_id,
        school_id=school_id,
        document_id=doc.id,
        document_version_id=None,
        resource_kind=_KIND,
        requirement_id=requirement.id,
        link_role="EVIDENCE",
        created_by_user_id=ctx.actor_user_id,
    )
    session.add(link)
    session.flush()
    tenant_event(
        session, ctx, "institutional_document_link.created", link,
        changes={"resource_kind": _KIND, "requirement_id": requirement.id, "document_id": doc.id},
    )
    return link


def remove_evidence(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, link_id: int, *, reason: str
) -> InstitutionalDocumentLink:
    lock_organization(session, organization_id, exclusive=False)
    _authorize(session, ctx, organization_id, school_id, "document.manage", active=True)
    link = session.scalar(
        select(InstitutionalDocumentLink)
        .where(
            InstitutionalDocumentLink.organization_id == organization_id,
            InstitutionalDocumentLink.school_id == school_id,
            InstitutionalDocumentLink.resource_kind == _KIND,
            InstitutionalDocumentLink.id == link_id,
        )
        .with_for_update()
    )
    if link is None:
        raise NotFound("Evidence association not found.")
    return end_link(session, ctx, link, reason)


def evidence_history(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, requirement_id: int
) -> list[InstitutionalDocumentLink]:
    """Every association this School ever made under the requirement's code, current and removed."""
    _authorize(session, ctx, organization_id, school_id, VIEW, active=False)
    row = session.scalar(
        select(ComplianceRequirement).where(
            ComplianceRequirement.organization_id == organization_id,
            ComplianceRequirement.id == requirement_id,
            or_(ComplianceRequirement.school_id.is_(None), ComplianceRequirement.school_id == school_id),
        )
    )
    if row is None:
        raise NotFound("Document requirement not found.")
    return [link for link, _ in _links(session, organization_id, school_id, {row.requirement_code}, include_removed=True)]
