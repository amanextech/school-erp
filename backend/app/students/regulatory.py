"""Regulatory mapping foundation (STU-021, mapping side) and the student facts the exchange contracts read.

A mapping is an institution's own statement of which student facts feed which fields of an authority's reporting
context. Nothing ships built in and no requirement is invented: with no active mapping there is nothing to evaluate,
and an unconfigured requirement is simply absent. The mapping only *names* sources; it never copies a student value
into the mapping, and evaluation reports presence and validity, never values.

Lifecycle: a version is a DRAFT (editable) until activated with the reference of the instruction or circular it
implements and an effective date; activating retires the version it replaces. An active version is immutable, and a
change is the next version. Nothing is submitted anywhere: this is configuration and validation only.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.academics.models import AcademicClass, AcademicSection, AcademicStream, AcademicYear
from app.audit.events import tenant_event
from app.authz.access import Access
from app.authz.context import AuthContext
from app.errors import CodedConflict, ConcurrentUpdate, InvalidInput, NotFound
from app.organizations.models import Campus
from app.students._scope import begin, history_cutoff
from app.students.enrollment_models import StudentEnrollment, StudentEnrollmentPlacement
from app.students.models import StudentIdentityVersion, StudentPersonalDetail, StudentSchoolRecord
from app.students.register_models import StudentIdentifier
from app.students.regulatory_models import (
    StudentGovernmentIdentifier,
    StudentGovernmentIdType,
    StudentRegulatoryMapping,
)
from app.students.reports import ist_today
from app.students.service import _clean, _utcnow

MANAGE = "student_regulatory.manage"
GOV_VIEW = "student_government_id.view"
GOV_REVEAL = "student_government_id.reveal"
RULES = frozenset({"NONE", "NON_BLANK", "NUMERIC", "ALPHANUMERIC", "DATE"})
MAX_FIELDS = 100
GOV_PREFIX = "GOV_ID:"

# source -> permission that guards it elsewhere (None: the canonical id, which every caller already holds)
SOURCES: dict[str, str | None] = {
    "STUDENT_ID": None,
    "FULL_NAME": "student.view", "GIVEN_NAME": "student.view", "FAMILY_NAME": "student.view",
    "DATE_OF_BIRTH": "student.view", "GENDER": "student.view",
    "RECORD_STATUS": "student.view", "RECORD_STARTED_ON": "student.view",
    "ADMISSION_NUMBER": "student_identifier.view", "GR_NUMBER": "student_identifier.view",
    "ACADEMIC_YEAR_NAME": "student_enrollment.view", "ENROLLMENT_STATUS": "student_enrollment.view",
    "ENROLLED_ON": "student_enrollment.view", "CLASS_NAME": "student_enrollment.view",
    "STREAM_NAME": "student_enrollment.view", "SECTION_NAME": "student_enrollment.view",
    "CAMPUS_NAME": "student_enrollment.view",
}


# --- mapping fields -------------------------------------------------------------------------------------------------


def normalize_fields(raw: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not isinstance(raw, list) or not raw or len(raw) > MAX_FIELDS:
        raise InvalidInput(f"A mapping needs between 1 and {MAX_FIELDS} fields.")
    out, seen = [], set()
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise InvalidInput("Each mapping field must be an object.")
        raw_source = str(item.get("source", "")).strip()
        if raw_source.upper().startswith(GOV_PREFIX):
            source = GOV_PREFIX + raw_source[len(GOV_PREFIX):].strip().upper()
        else:
            source = raw_source.upper()
        target = str(item.get("target", "")).strip()
        if not (source in SOURCES or (source.startswith(GOV_PREFIX) and len(source) > len(GOV_PREFIX))):
            raise InvalidInput(f"Field {index + 1}: unknown source.")
        if not target or len(target) > 80 or not all(c.isalnum() or c in "_.- " for c in target):
            raise InvalidInput(f"Field {index + 1}: target must be 1-80 letters, digits, space, '_', '-' or '.'.")
        if target.lower() in seen:
            raise InvalidInput(f"Field {index + 1}: duplicate target.")
        seen.add(target.lower())
        rule = str(item.get("validation", "NONE")).strip().upper()
        if rule not in RULES:
            raise InvalidInput(f"Field {index + 1}: unknown validation rule.")
        max_length = item.get("max_length")
        if max_length is not None and (not isinstance(max_length, int) or isinstance(max_length, bool) or not 1 <= max_length <= 500):
            raise InvalidInput(f"Field {index + 1}: max_length must be 1-500.")
        required = item.get("required", False)
        if not isinstance(required, bool):
            raise InvalidInput(f"Field {index + 1}: required must be true or false.")
        out.append({"source": source, "target": target, "required": required, "validation": rule, "max_length": max_length})
    return out


def _check_gov_sources(session: Session, organization_id: int, school_id: int, fields: list[dict[str, Any]], *, active: bool) -> None:
    codes = {f["source"][len(GOV_PREFIX):] for f in fields if f["source"].startswith(GOV_PREFIX)}
    if not codes:
        return
    query = select(StudentGovernmentIdType.type_code).where(
        StudentGovernmentIdType.organization_id == organization_id,
        StudentGovernmentIdType.type_code.in_(codes),
        or_(StudentGovernmentIdType.school_id == school_id, StudentGovernmentIdType.school_id.is_(None)),
    )
    if active:
        query = query.where(StudentGovernmentIdType.status == "ACTIVE")
    found = set(session.scalars(query))
    if codes - found:
        raise InvalidInput("A government-identifier source names a type that is not defined" + (" or is retired." if active else "."))


# --- mapping lifecycle ----------------------------------------------------------------------------------------------


def _scope(access: Access, trust_wide: bool, school_id: int) -> int | None:
    if trust_wide and MANAGE not in access.tenant:
        raise InvalidInput("Only a trust-level administrator can configure a trust-wide mapping.")
    return None if trust_wide else school_id


def _mapping(session: Session, organization_id: int, school_id: int, mapping_id: int, *, for_update: bool = False) -> StudentRegulatoryMapping:
    query = select(StudentRegulatoryMapping).where(
        StudentRegulatoryMapping.organization_id == organization_id, StudentRegulatoryMapping.id == mapping_id,
        or_(StudentRegulatoryMapping.school_id == school_id, StudentRegulatoryMapping.school_id.is_(None)),
    )
    if for_update:
        query = query.with_for_update()
    row = session.scalar(query)
    if row is None:
        raise NotFound("Mapping not found.")
    return row


def _insert_version(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, scope: int | None, *, code: str, name: str,
    authority_name: str, reporting_context: str, fields: list[dict[str, Any]],
) -> StudentRegulatoryMapping:
    latest = session.scalar(select(func.max(StudentRegulatoryMapping.version_number)).where(
        StudentRegulatoryMapping.organization_id == organization_id,
        StudentRegulatoryMapping.scope_key == (scope or 0), StudentRegulatoryMapping.mapping_code == code))
    open_draft = session.scalar(select(StudentRegulatoryMapping.id).where(
        StudentRegulatoryMapping.organization_id == organization_id,
        StudentRegulatoryMapping.scope_key == (scope or 0), StudentRegulatoryMapping.mapping_code == code,
        StudentRegulatoryMapping.status == "DRAFT").limit(1))
    if open_draft is not None:
        raise CodedConflict("A draft of this mapping already exists. Edit or activate it first.", reason="DRAFT_OPEN")
    row = StudentRegulatoryMapping(
        organization_id=organization_id, school_id=scope, mapping_code=code, version_number=(latest or 0) + 1,
        name=_clean(name, "name", 160, required=True), authority_name=_clean(authority_name, "authority_name", 160, required=True),
        reporting_context=_clean(reporting_context, "reporting_context", 160, required=True), status="DRAFT",
        fields_json=json.dumps(fields, separators=(",", ":")), created_by_user_id=ctx.actor_user_id,
    )
    try:
        with session.begin_nested():
            session.add(row)
            session.flush()
    except IntegrityError as exc:
        raise CodedConflict("Another version was created at the same time; try again.", reason="MAPPING_RACE") from exc
    tenant_event(session, ctx, "student_regulatory_mapping.created", row,
                 changes={"code": code, "version": row.version_number}, school_id=school_id)
    return row


def create_mapping(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, *, mapping_code: str, name: str,
    authority_name: str, reporting_context: str, fields: list[dict[str, Any]], trust_wide: bool = False,
) -> StudentRegulatoryMapping:
    _, access = begin(session, ctx, organization_id, school_id, MANAGE, write=True)
    scope = _scope(access, trust_wide, school_id)
    code = (mapping_code or "").strip().upper()
    if not code or len(code) > 64 or not all(c.isalnum() or c in "_-." for c in code):
        raise InvalidInput("mapping_code must be 1-64 letters, digits, '_', '-' or '.'.")
    clean = normalize_fields(fields)
    _check_gov_sources(session, organization_id, school_id, clean, active=False)
    return _insert_version(session, ctx, organization_id, school_id, scope, code=code, name=name,
                           authority_name=authority_name, reporting_context=reporting_context, fields=clean)


def new_version(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, mapping_id: int
) -> StudentRegulatoryMapping:
    """The next draft, starting from a copy of an existing version's fields."""
    _, access = begin(session, ctx, organization_id, school_id, MANAGE, write=True)
    source = _mapping(session, organization_id, school_id, mapping_id)
    if source.school_id is None and MANAGE not in access.tenant:
        raise InvalidInput("Only a trust-level administrator can configure a trust-wide mapping.")
    return _insert_version(session, ctx, organization_id, school_id, source.school_id, code=source.mapping_code,
                           name=source.name, authority_name=source.authority_name,
                           reporting_context=source.reporting_context, fields=json.loads(source.fields_json))


def update_draft(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, mapping_id: int, *,
    expected_row_version: int, name: str | None, authority_name: str | None, reporting_context: str | None,
    fields: list[dict[str, Any]] | None,
) -> StudentRegulatoryMapping:
    _, access = begin(session, ctx, organization_id, school_id, MANAGE, write=True)
    row = _mapping(session, organization_id, school_id, mapping_id, for_update=True)
    if row.school_id is None and MANAGE not in access.tenant:
        raise InvalidInput("Only a trust-level administrator can configure a trust-wide mapping.")
    if row.row_version != expected_row_version:
        raise ConcurrentUpdate("The record was changed by someone else.")
    if row.status != "DRAFT":
        raise CodedConflict("Only a draft can be edited. Create the next version instead.", reason="MAPPING_STATE")
    if name is not None:
        row.name = _clean(name, "name", 160, required=True)
    if authority_name is not None:
        row.authority_name = _clean(authority_name, "authority_name", 160, required=True)
    if reporting_context is not None:
        row.reporting_context = _clean(reporting_context, "reporting_context", 160, required=True)
    if fields is not None:
        clean = normalize_fields(fields)
        _check_gov_sources(session, organization_id, school_id, clean, active=False)
        row.fields_json = json.dumps(clean, separators=(",", ":"))
    tenant_event(session, ctx, "student_regulatory_mapping.updated", row,
                 changes={"code": row.mapping_code, "version": row.version_number}, school_id=school_id)
    return row


def activate_mapping(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, mapping_id: int, *,
    basis_reference: str, effective_from: date | None, effective_to: date | None, expected_row_version: int,
) -> StudentRegulatoryMapping:
    """Make the draft the one active version of its code and scope, retiring the version it replaces."""
    _, access = begin(session, ctx, organization_id, school_id, MANAGE, write=True)
    row = _mapping(session, organization_id, school_id, mapping_id, for_update=True)
    if row.school_id is None and MANAGE not in access.tenant:
        raise InvalidInput("Only a trust-level administrator can activate a trust-wide mapping.")
    if row.row_version != expected_row_version:
        raise ConcurrentUpdate("The record was changed by someone else.")
    if row.status != "DRAFT":
        raise CodedConflict("Only a draft can be activated.", reason="MAPPING_STATE")
    start = effective_from or ist_today()
    if effective_to is not None and effective_to < start:
        raise InvalidInput("effective_to cannot be before effective_from.")
    fields = normalize_fields(json.loads(row.fields_json))
    _check_gov_sources(session, organization_id, school_id, fields, active=True)
    previous = session.scalar(select(StudentRegulatoryMapping).where(
        StudentRegulatoryMapping.organization_id == organization_id,
        StudentRegulatoryMapping.scope_key == (row.school_id or 0),
        StudentRegulatoryMapping.mapping_code == row.mapping_code, StudentRegulatoryMapping.status == "ACTIVE",
    ).with_for_update())
    if previous is not None:
        previous.status = "RETIRED"
        session.flush()
    row.status = "ACTIVE"
    row.basis_reference = _clean(basis_reference, "basis_reference", 240, required=True)
    row.effective_from, row.effective_to = start, effective_to
    row.activated_by_user_id, row.activated_at = ctx.actor_user_id, _utcnow()
    tenant_event(session, ctx, "student_regulatory_mapping.activated", row,
                 changes={"code": row.mapping_code, "version": row.version_number,
                          "replaced": previous.version_number if previous else None}, school_id=school_id)
    return row


def retire_mapping(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, mapping_id: int, *, expected_row_version: int
) -> StudentRegulatoryMapping:
    _, access = begin(session, ctx, organization_id, school_id, MANAGE, write=True)
    row = _mapping(session, organization_id, school_id, mapping_id, for_update=True)
    if row.school_id is None and MANAGE not in access.tenant:
        raise InvalidInput("Only a trust-level administrator can retire a trust-wide mapping.")
    if row.row_version != expected_row_version:
        raise ConcurrentUpdate("The record was changed by someone else.")
    if row.status != "ACTIVE":
        raise CodedConflict("Only an active mapping can be retired.", reason="MAPPING_STATE")
    row.status = "RETIRED"
    tenant_event(session, ctx, "student_regulatory_mapping.retired", row,
                 changes={"code": row.mapping_code, "version": row.version_number}, school_id=school_id)
    return row


def list_mappings(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, *, code: str | None = None, status: str | None = None
) -> list[StudentRegulatoryMapping]:
    begin(session, ctx, organization_id, school_id, MANAGE)
    query = select(StudentRegulatoryMapping).where(
        StudentRegulatoryMapping.organization_id == organization_id,
        or_(StudentRegulatoryMapping.school_id == school_id, StudentRegulatoryMapping.school_id.is_(None)),
    )
    if code:
        query = query.where(StudentRegulatoryMapping.mapping_code == code.strip().upper())
    if status:
        query = query.where(StudentRegulatoryMapping.status == status)
    return list(session.scalars(query.order_by(StudentRegulatoryMapping.mapping_code, StudentRegulatoryMapping.version_number.desc())))


def get_mapping(session: Session, ctx: AuthContext, organization_id: int, school_id: int, mapping_id: int) -> StudentRegulatoryMapping:
    begin(session, ctx, organization_id, school_id, MANAGE)
    return _mapping(session, organization_id, school_id, mapping_id)


def mapping_fields(row: StudentRegulatoryMapping) -> list[dict[str, Any]]:
    return json.loads(row.fields_json)


# --- student facts --------------------------------------------------------------------------------------------------


@dataclass
class Facts:
    visible: set[int]
    values: dict[int, dict[str, Any]]
    denied: set[str]  # sources the caller may not read


def _is_date(value: Any) -> bool:
    if isinstance(value, date):
        return True
    try:
        date.fromisoformat(str(value))
        return True
    except ValueError:
        return False


def student_facts(
    session: Session, organization_id: int, school_id: int, student_ids: list[int], sources: set[str], access: Access,
    *, reveal_gov: bool = False,
) -> Facts:
    """The facts a school may read about students it has a record of. Unreadable sources are named in ``denied``
    and never filled; students the school has no record of are simply absent from ``visible``."""
    denied = set()
    for source in sources:
        perm = GOV_VIEW if source.startswith(GOV_PREFIX) else SOURCES.get(source)
        if perm is not None and not access.allows(perm, school_id):
            denied.add(source)
    ids = sorted(set(student_ids))
    visible = set(session.scalars(select(StudentSchoolRecord.student_id).where(
        StudentSchoolRecord.organization_id == organization_id, StudentSchoolRecord.school_id == school_id,
        StudentSchoolRecord.student_id.in_(ids))))
    values: dict[int, dict[str, Any]] = {i: {"STUDENT_ID": i} for i in visible}
    live = sorted(visible)
    if not live:
        return Facts(visible, values, denied)
    wanted = sources - denied
    if wanted & {"FULL_NAME", "GIVEN_NAME", "FAMILY_NAME", "DATE_OF_BIRTH"}:
        for v in session.scalars(select(StudentIdentityVersion).where(
                StudentIdentityVersion.organization_id == organization_id, StudentIdentityVersion.student_id.in_(live),
                StudentIdentityVersion.superseded_at.is_(None))):
            values[v.student_id].update(FULL_NAME=v.full_name, GIVEN_NAME=v.given_name, FAMILY_NAME=v.family_name,
                                        DATE_OF_BIRTH=v.date_of_birth)
    if "GENDER" in wanted:
        for sid, gender in session.execute(select(StudentPersonalDetail.student_id, StudentPersonalDetail.gender).where(
                StudentPersonalDetail.organization_id == organization_id, StudentPersonalDetail.student_id.in_(live))):
            values[sid]["GENDER"] = gender
    records: dict[int, StudentSchoolRecord] = {}
    for rec in session.scalars(select(StudentSchoolRecord).where(
            StudentSchoolRecord.organization_id == organization_id, StudentSchoolRecord.school_id == school_id,
            StudentSchoolRecord.student_id.in_(live)).order_by(StudentSchoolRecord.started_on, StudentSchoolRecord.id)):
        current = records.get(rec.student_id)
        if current is None or rec.status == "ACTIVE" or current.status != "ACTIVE":
            records[rec.student_id] = rec
    for sid, rec in records.items():
        values[sid].update(RECORD_STATUS=rec.status, RECORD_STARTED_ON=rec.started_on)
    if wanted & {"ADMISSION_NUMBER", "GR_NUMBER"}:
        by_record = {rec.id: sid for sid, rec in records.items()}
        for ident in session.scalars(select(StudentIdentifier).where(
                StudentIdentifier.organization_id == organization_id,
                StudentIdentifier.student_school_record_id.in_(list(by_record)), StudentIdentifier.status == "CURRENT")):
            key = "ADMISSION_NUMBER" if ident.registry_type == "ADMISSION_NO" else "GR_NUMBER"
            values[by_record[ident.student_school_record_id]][key] = ident.identifier_value
    if wanted & {"ACADEMIC_YEAR_NAME", "ENROLLMENT_STATUS", "ENROLLED_ON", "CLASS_NAME", "STREAM_NAME", "SECTION_NAME", "CAMPUS_NAME"}:
        E, P = StudentEnrollment, StudentEnrollmentPlacement
        for e, p, year, klass, stream, section, campus in session.execute(
            select(E, P, AcademicYear.name, AcademicClass.name, AcademicStream.name, AcademicSection.name, Campus.name)
            .join(P, (P.organization_id == E.organization_id) & (P.enrollment_id == E.id) & (P.status == "CURRENT"))
            .join(AcademicYear, (AcademicYear.organization_id == E.organization_id) & (AcademicYear.id == E.academic_year_id))
            .outerjoin(AcademicClass, (AcademicClass.organization_id == P.organization_id) & (AcademicClass.id == P.class_id))
            .outerjoin(AcademicStream, (AcademicStream.organization_id == P.organization_id) & (AcademicStream.id == P.stream_id))
            .outerjoin(AcademicSection, (AcademicSection.organization_id == P.organization_id) & (AcademicSection.id == P.section_id))
            .outerjoin(Campus, (Campus.organization_id == P.organization_id) & (Campus.id == P.campus_id))
            .where(E.organization_id == organization_id, E.school_id == school_id, E.student_id.in_(live), E.status == "ACTIVE")
        ).all():
            values[e.student_id].update(ACADEMIC_YEAR_NAME=year, ENROLLMENT_STATUS=e.status, ENROLLED_ON=e.started_on,
                                        CLASS_NAME=klass, STREAM_NAME=stream, SECTION_NAME=section, CAMPUS_NAME=campus)
    gov_codes = {s[len(GOV_PREFIX):] for s in wanted if s.startswith(GOV_PREFIX)}
    if gov_codes:
        has_live = set(session.scalars(select(StudentSchoolRecord.student_id).where(
            StudentSchoolRecord.organization_id == organization_id, StudentSchoolRecord.school_id == school_id,
            StudentSchoolRecord.student_id.in_(live), StudentSchoolRecord.status == "ACTIVE")))
        cutoffs = {sid: history_cutoff(session, organization_id, school_id, sid) for sid in live if sid not in has_live}
        G, T = StudentGovernmentIdentifier, StudentGovernmentIdType
        for g, code in session.execute(
            select(G, T.type_code).join(T, (T.organization_id == G.organization_id) & (T.id == G.type_id)).where(
                G.organization_id == organization_id, G.student_id.in_(live), G.status == "CURRENT",
                T.type_code.in_(gov_codes), or_(G.school_id == school_id, G.school_id.is_(None)))
        ).all():
            cutoff = cutoffs.get(g.student_id)
            if cutoff is not None and g.created_at >= cutoff:
                continue
            values[g.student_id][GOV_PREFIX + code] = g.identifier_value if reveal_gov else "PRESENT"
    return Facts(visible, values, denied)


# --- evaluation -----------------------------------------------------------------------------------------------------


def _problem(rule: str, max_length: int | None, value: Any) -> str | None:
    text = value.isoformat() if isinstance(value, date) else str(value)
    if rule in ("NON_BLANK", "NUMERIC", "ALPHANUMERIC") and not text.strip():
        return "BLANK"
    if rule == "NUMERIC" and not (text.isascii() and text.isdigit()):
        return "NOT_NUMERIC"
    if rule == "ALPHANUMERIC" and not (text.isascii() and text.isalnum()):
        return "NOT_ALPHANUMERIC"
    if rule == "DATE" and not _is_date(value):
        return "NOT_A_DATE"
    if max_length is not None and len(text) > max_length:
        return "TOO_LONG"
    return None


def evaluate_mapping(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, mapping_id: int, student_ids: list[int]
) -> dict[str, Any]:
    """For each student: which required fields are missing and which present values break a rule. No values."""
    _, access = begin(session, ctx, organization_id, school_id, MANAGE)
    row = _mapping(session, organization_id, school_id, mapping_id)
    if not student_ids or len(student_ids) > 500:
        raise InvalidInput("Give between 1 and 500 student ids.")
    fields = mapping_fields(row)
    facts = student_facts(session, organization_id, school_id, student_ids, {f["source"] for f in fields}, access)
    results, counts = [], {"complete": 0, "incomplete": 0, "not_found": 0}
    for sid in dict.fromkeys(student_ids):
        if sid not in facts.visible:
            results.append({"student_id": sid, "status": "NOT_FOUND", "problems": []})
            counts["not_found"] += 1
            continue
        problems = []
        for f in fields:
            if f["source"] in facts.denied:
                problems.append({"target": f["target"], "code": "SOURCE_NOT_PERMITTED"})
                continue
            value = facts.values[sid].get(f["source"])
            if value is None or (isinstance(value, str) and not value.strip()):
                if f["required"]:
                    problems.append({"target": f["target"], "code": "MISSING_REQUIRED"})
                continue
            issue = None if f["source"].startswith(GOV_PREFIX) else _problem(f["validation"], f["max_length"], value)
            if issue:
                problems.append({"target": f["target"], "code": issue})
        results.append({"student_id": sid, "status": "COMPLETE" if not problems else "INCOMPLETE", "problems": problems})
        counts["complete" if not problems else "incomplete"] += 1
    return {"mapping_id": row.id, "mapping_code": row.mapping_code, "version": row.version_number,
            "status": row.status, "counts": counts, "results": results}
