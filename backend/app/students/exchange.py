"""Student data-exchange contracts (STU-029): versioned schemas, authorized export, validate-only inbound.

This is not an integration platform. It is a small set of explicit, versioned record contracts that carry the
canonical student id and the facts a school already holds, so an authorized caller (or a later, separately approved
integration) can exchange them in one stable shape. There is no connector, credential, schedule or external call.

Rules held here
---------------
* A schema is code: ``code`` + integer ``version`` + explicit fields (type, required, enum, maximum length, the
  permission that guards the field). A published version never changes; a change is the next version. Each carries a
  fingerprint so a consumer can tell contracts apart.
* Export reads only students the school has a record of, through the same facts every other read uses. A field the
  caller may not read is omitted (and named in ``fields``), never blanked; a student the school cannot see and one
  that does not exist both come back as ``NOT_FOUND``. Contact details, documents and sensitive details are in no
  schema. Government identifier values travel only in a regulatory export, only with
  ``student_government_id.reveal``, and are flagged in the audit record.
* Inbound data is **validated, never applied**. A record that names a ``student_id`` is checked against a student the
  school may see; a record without one is classified as a candidate new student, who can only be created by the
  import workflow (STU-008) with its authorization, duplicate and numbering protections. This module cannot create or
  change a student, so it cannot bypass those controls or the identity-review rules.
* Every export and validation leaves an audit record with counts and the schema, never a value.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.audit.events import tenant_event
from app.authz.context import AuthContext
from app.errors import CodedConflict, InvalidInput, NotFound
from app.students import regulatory as reg
from app.students import relationships as rel_svc
from app.students._scope import begin
from app.students.enrollment_models import StudentEnrollment, StudentEnrollmentPlacement
from app.students.reports import ist_today

USE = "student_exchange.use"
MAX_EXPORT_STUDENTS = 500
MAX_VALIDATE_RECORDS = 500
GENDERS = ("FEMALE", "MALE", "OTHER", "UNDISCLOSED")
RECORD_STATUSES = ("ACTIVE", "ENDED")
ENROLLMENT_STATUSES = ("PLANNED", "ACTIVE", "ENDED", "CANCELLED")


@dataclass(frozen=True)
class Field:
    name: str
    type: str  # integer | string | date | boolean
    required: bool = False
    description: str = ""
    permission: str | None = None
    enum: tuple[str, ...] | None = None
    max_length: int | None = None
    sensitivity: str = "PERSONAL"  # IDENTIFIER | PERSONAL

    def public(self) -> dict[str, Any]:
        return {"name": self.name, "type": self.type, "required": self.required, "description": self.description,
                "permission": self.permission, "enum": list(self.enum) if self.enum else None,
                "max_length": self.max_length, "sensitivity": self.sensitivity}


@dataclass(frozen=True)
class Schema:
    code: str
    version: int
    title: str
    permission: str
    fields: tuple[Field, ...]
    dynamic: bool = False  # regulatory: the fields come from a mapping

    def fingerprint(self) -> str:
        body = json.dumps([self.code, self.version, [f.public() for f in self.fields], self.dynamic], sort_keys=True)
        return hashlib.sha256(body.encode()).hexdigest()[:16]

    def public(self) -> dict[str, Any]:
        return {"code": self.code, "version": self.version, "title": self.title, "permission": self.permission,
                "fields": [f.public() for f in self.fields], "dynamic": self.dynamic, "fingerprint": self.fingerprint(),
                "inbound": "validate_only"}


_ID = Field("student_id", "integer", True, "Canonical student id", None, sensitivity="IDENTIFIER")

SCHEMAS: dict[tuple[str, int], Schema] = {
    ("student.core", 1): Schema("student.core", 1, "Student identity and institutional record", "student.view", (
        _ID,
        Field("full_name", "string", True, "Current legal name", "student.view", max_length=160),
        Field("date_of_birth", "date", False, "Date of birth", "student.view"),
        Field("gender", "string", False, "Recorded gender", "student.view", enum=GENDERS),
        Field("record_status", "string", False, "State of the school's record", "student.view", enum=RECORD_STATUSES),
        Field("record_started_on", "date", False, "Start of the school's record", "student.view"),
        Field("admission_number", "string", False, "Current admission number", "student_identifier.view",
              max_length=120, sensitivity="IDENTIFIER"),
        Field("gr_number", "string", False, "Current General Register number", "student_identifier.view",
              max_length=120, sensitivity="IDENTIFIER"),
    )),
    ("student.enrollment", 1): Schema("student.enrollment", 1, "Current academic enrollment and placement",
                                      "student_enrollment.view", (
        _ID,
        Field("enrollment_id", "integer", True, "Enrollment id", "student_enrollment.view", sensitivity="IDENTIFIER"),
        Field("academic_year_id", "integer", True, "Academic year id", "student_enrollment.view", sensitivity="IDENTIFIER"),
        Field("academic_year_name", "string", False, "Academic year name", "student_enrollment.view", max_length=160),
        Field("enrollment_status", "string", True, "Enrollment state", "student_enrollment.view", enum=ENROLLMENT_STATUSES),
        Field("enrolled_on", "date", False, "Start of the enrollment", "student_enrollment.view"),
        Field("class_id", "integer", False, "Class id", "student_enrollment.view", sensitivity="IDENTIFIER"),
        Field("class_name", "string", False, "Class name", "student_enrollment.view", max_length=160),
        Field("stream_name", "string", False, "Stream name", "student_enrollment.view", max_length=160),
        Field("section_id", "integer", False, "Section id", "student_enrollment.view", sensitivity="IDENTIFIER"),
        Field("section_name", "string", False, "Section name", "student_enrollment.view", max_length=160),
        Field("campus_id", "integer", False, "Campus id (optional placement)", "student_enrollment.view", sensitivity="IDENTIFIER"),
        Field("campus_name", "string", False, "Campus name", "student_enrollment.view", max_length=180),
    )),
    ("student.guardian", 1): Schema("student.guardian", 1, "Guardian relationships (no contact details)",
                                    "student_relationship.view", (
        _ID,
        Field("relationship_id", "integer", True, "Relationship id", "student_relationship.view", sensitivity="IDENTIFIER"),
        Field("person_id", "integer", True, "Related person id", "student_relationship.view", sensitivity="IDENTIFIER"),
        Field("guardian_name", "string", True, "Guardian's name", "student_relationship.view", max_length=160),
        Field("relationship_type", "string", True, "Relationship to the student", "student_relationship.view", max_length=32),
        Field("relationship_status", "string", False, "Relationship state", "student_relationship.view", max_length=24),
        Field("is_primary", "boolean", False, "Primary guardian", "student_relationship.view"),
        Field("started_on", "date", False, "Start of the relationship", "student_relationship.view"),
        Field("ended_on", "date", False, "End of the relationship", "student_relationship.view"),
    )),
    ("student.regulatory", 1): Schema("student.regulatory", 1, "Student facts shaped by an active regulatory mapping",
                                      reg.MANAGE, (_ID,), dynamic=True),
}


def list_schemas(session: Session, ctx: AuthContext, organization_id: int, school_id: int) -> list[dict[str, Any]]:
    begin(session, ctx, organization_id, school_id, USE)
    return [s.public() for s in SCHEMAS.values()]


def get_schema(session: Session, ctx: AuthContext, organization_id: int, school_id: int, code: str, version: int) -> dict[str, Any]:
    begin(session, ctx, organization_id, school_id, USE)
    return _schema(code, version).public()


def _schema(code: str, version: int) -> Schema:
    schema = SCHEMAS.get((code, version))
    if schema is None:
        raise NotFound("Unknown exchange schema or version.")
    return schema


def _jsonable(value: Any) -> Any:
    return value.isoformat() if isinstance(value, (date, datetime)) else value


def _selection(
    session: Session, organization_id: int, school_id: int, student_ids: list[int] | None,
    academic_year_id: int | None, class_id: int | None, section_id: int | None,
) -> list[int]:
    if (student_ids is None) == (academic_year_id is None):
        raise InvalidInput("Give either student_ids or academic_year_id.")
    if student_ids is not None:
        if not student_ids or len(student_ids) > 200:
            raise InvalidInput("Give between 1 and 200 student ids.")
        return list(dict.fromkeys(student_ids))
    E, P = StudentEnrollment, StudentEnrollmentPlacement
    query = (
        select(E.student_id).join(P, and_(P.organization_id == E.organization_id, P.enrollment_id == E.id, P.status == "CURRENT"))
        .where(E.organization_id == organization_id, E.school_id == school_id, E.academic_year_id == academic_year_id,
               E.status == "ACTIVE")
        .order_by(E.student_id)
    )
    if class_id is not None:
        query = query.where(P.class_id == class_id)
    if section_id is not None:
        query = query.where(P.section_id == section_id)
    ids = list(session.scalars(query.limit(MAX_EXPORT_STUDENTS + 1)))
    if len(ids) > MAX_EXPORT_STUDENTS:
        raise InvalidInput(f"The selection exceeds {MAX_EXPORT_STUDENTS} students. Narrow it by class or section.")
    return ids


def export_records(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, *, code: str, version: int,
    student_ids: list[int] | None = None, academic_year_id: int | None = None, class_id: int | None = None,
    section_id: int | None = None, mapping_id: int | None = None,
) -> dict[str, Any]:
    school, access = begin(session, ctx, organization_id, school_id, USE)
    schema = _schema(code, version)
    access.require(schema.permission, school_id)
    ids = _selection(session, organization_id, school_id, student_ids, academic_year_id, class_id, section_id)
    errors: list[dict[str, Any]] = []
    denied: list[str] = []
    gov_included = False

    if schema.code == "student.guardian":
        fields = [f for f in schema.fields]
        records: list[dict[str, Any]] = []
        facts = reg.student_facts(session, organization_id, school_id, ids, set(), access)
        for sid in ids:
            if sid not in facts.visible:
                errors.append({"student_id": sid, "code": "NOT_FOUND"})
                continue
            for r, p, _current in rel_svc.list_guardians(session, ctx, organization_id, school_id, sid,
                                                          as_of=None, include_history=False):
                records.append({"student_id": sid, "relationship_id": r.id, "person_id": p.id,
                                "guardian_name": p.full_name, "relationship_type": r.relationship_type,
                                "relationship_status": r.status, "is_primary": bool(r.is_primary),
                                "started_on": _jsonable(r.started_on), "ended_on": _jsonable(r.ended_on)})
        names = [f.name for f in fields]
    elif schema.dynamic:
        if mapping_id is None:
            raise InvalidInput("mapping_id is required for the regulatory schema.")
        mapping = reg.get_mapping(session, ctx, organization_id, school_id, mapping_id)
        today = ist_today()
        if mapping.status != "ACTIVE" or (mapping.effective_from and mapping.effective_from > today) or (
            mapping.effective_to and mapping.effective_to < today
        ):
            raise CodedConflict("Only an active mapping in its effective period can be exported.", reason="MAPPING_NOT_ACTIVE")
        mapped = reg.mapping_fields(mapping)
        facts = reg.student_facts(session, organization_id, school_id, ids, {m["source"] for m in mapped}, access,
                                  reveal_gov=access.allows(reg.GOV_REVEAL, school_id))
        gov_denied = {m["source"] for m in mapped if m["source"].startswith(reg.GOV_PREFIX)
                      and not access.allows(reg.GOV_REVEAL, school_id)}
        unreadable = facts.denied | gov_denied
        denied = sorted(m["target"] for m in mapped if m["source"] in unreadable)
        used = [m for m in mapped if m["source"] not in unreadable]
        gov_included = any(m["source"].startswith(reg.GOV_PREFIX) for m in used)
        names = ["student_id"] + [m["target"] for m in used]
        records = []
        for sid in ids:
            if sid not in facts.visible:
                errors.append({"student_id": sid, "code": "NOT_FOUND"})
                continue
            row = {"student_id": sid}
            for m in used:
                row[m["target"]] = _jsonable(facts.values[sid].get(m["source"]))
            records.append(row)
    else:
        usable = [f for f in schema.fields if f.permission is None or access.allows(f.permission, school_id)]
        names = [f.name for f in usable]
        denied = sorted(f.name for f in schema.fields if f not in usable)
        sources = {_SOURCE_OF[(schema.code, f.name)] for f in usable if (schema.code, f.name) in _SOURCE_OF}
        if schema.code == "student.enrollment":
            records = _enrollment_records(session, organization_id, school_id, ids, access, errors, names)
        else:
            facts = reg.student_facts(session, organization_id, school_id, ids, sources, access)
            records = []
            for sid in ids:
                if sid not in facts.visible:
                    errors.append({"student_id": sid, "code": "NOT_FOUND"})
                    continue
                records.append({
                    f.name: sid if f.name == "student_id" else _jsonable(facts.values[sid].get(_SOURCE_OF[(schema.code, f.name)]))
                    for f in usable
                })
    tenant_event(
        session, ctx, "student_exchange.exported", school,
        changes={"schema": schema.code, "version": schema.version, "requested": len(ids), "records": len(records),
                 "not_found": len(errors), "government_identifiers": gov_included, "mapping_id": mapping_id},
        school_id=school_id,
    )
    return {"schema": schema.code, "version": schema.version, "fingerprint": schema.fingerprint(),
            "generated_at": datetime.now().astimezone().isoformat(), "fields": names, "omitted_fields": denied,
            "count": len(records), "records": records, "errors": errors}


# the fact each core field is read from
_SOURCE_OF: dict[tuple[str, str], str] = {
    ("student.core", "student_id"): "STUDENT_ID", ("student.core", "full_name"): "FULL_NAME",
    ("student.core", "date_of_birth"): "DATE_OF_BIRTH", ("student.core", "gender"): "GENDER",
    ("student.core", "record_status"): "RECORD_STATUS", ("student.core", "record_started_on"): "RECORD_STARTED_ON",
    ("student.core", "admission_number"): "ADMISSION_NUMBER", ("student.core", "gr_number"): "GR_NUMBER",
}


def _enrollment_records(session, organization_id, school_id, ids, access, errors, names) -> list[dict[str, Any]]:
    facts = reg.student_facts(session, organization_id, school_id, ids, {"STUDENT_ID"}, access)
    E, P = StudentEnrollment, StudentEnrollmentPlacement
    rows = {}
    for e, p in session.execute(
        select(E, P).join(P, and_(P.organization_id == E.organization_id, P.enrollment_id == E.id, P.status == "CURRENT"))
        .where(E.organization_id == organization_id, E.school_id == school_id, E.student_id.in_(sorted(facts.visible)),
               E.status == "ACTIVE")
    ).all():
        rows[e.student_id] = (e, p)
    detail = reg.student_facts(session, organization_id, school_id, ids,
                               {"ACADEMIC_YEAR_NAME", "STREAM_NAME", "CLASS_NAME", "SECTION_NAME", "CAMPUS_NAME"}, access)
    out = []
    for sid in ids:
        if sid not in facts.visible:
            errors.append({"student_id": sid, "code": "NOT_FOUND"})
            continue
        if sid not in rows:
            continue  # visible, but no current enrollment: nothing to exchange
        e, p = rows[sid]
        d = detail.values[sid]
        full = {"student_id": sid, "enrollment_id": e.id, "academic_year_id": e.academic_year_id,
                "academic_year_name": d.get("ACADEMIC_YEAR_NAME"), "enrollment_status": e.status,
                "enrolled_on": _jsonable(e.started_on), "class_id": p.class_id, "class_name": d.get("CLASS_NAME"),
                "stream_name": d.get("STREAM_NAME"), "section_id": p.section_id, "section_name": d.get("SECTION_NAME"),
                "campus_id": p.campus_id, "campus_name": d.get("CAMPUS_NAME")}
        out.append({k: full[k] for k in names})
    return out


# --- validate -------------------------------------------------------------------------------------------------------


def _check_type(field: Field, value: Any) -> str | None:
    if field.type == "integer":
        ok = isinstance(value, int) and not isinstance(value, bool)
    elif field.type == "boolean":
        ok = isinstance(value, bool)
    elif field.type == "date":
        ok = isinstance(value, str)
        if ok:
            try:
                date.fromisoformat(value)
            except ValueError:
                return "INVALID_DATE"
    else:
        ok = isinstance(value, str)
    if not ok:
        return "WRONG_TYPE"
    if field.enum and value not in field.enum:
        return "NOT_ALLOWED_VALUE"
    if field.max_length is not None and isinstance(value, str) and len(value) > field.max_length:
        return "TOO_LONG"
    return None


def validate_records(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, *, code: str, version: int,
    records: list[dict[str, Any]], mapping_id: int | None = None,
) -> dict[str, Any]:
    """Check records against a schema. Nothing is created or changed; see the module note on inbound data."""
    school, access = begin(session, ctx, organization_id, school_id, USE)
    schema = _schema(code, version)
    access.require(schema.permission, school_id)
    if not isinstance(records, list) or not records or len(records) > MAX_VALIDATE_RECORDS:
        raise InvalidInput(f"Give between 1 and {MAX_VALIDATE_RECORDS} records.")
    if schema.dynamic:
        if mapping_id is None:
            raise InvalidInput("mapping_id is required for the regulatory schema.")
        mapping = reg.get_mapping(session, ctx, organization_id, school_id, mapping_id)
        fields = [_ID] + [Field(m["target"], "string", m["required"], "", None, max_length=m["max_length"])
                          for m in reg.mapping_fields(mapping)]
    else:
        fields = list(schema.fields)
    by_name = {f.name: f for f in fields}
    ids = [r["student_id"] for r in records if isinstance(r, dict) and isinstance(r.get("student_id"), int)
           and not isinstance(r.get("student_id"), bool)]
    visible = reg.student_facts(session, organization_id, school_id, ids, set(), access).visible if ids else set()
    errors: list[dict[str, Any]] = []
    dispositions: list[str] = []
    invalid = 0
    for index, record in enumerate(records):
        problems: list[dict[str, Any]] = []
        if not isinstance(record, dict):
            errors.append({"index": index, "field": None, "code": "NOT_AN_OBJECT"})
            dispositions.append("INVALID")
            invalid += 1
            continue
        for name, value in record.items():
            field = by_name.get(name)
            if field is None:
                problems.append({"index": index, "field": str(name)[:60], "code": "UNKNOWN_FIELD"})
            elif field.permission and not access.allows(field.permission, school_id):
                problems.append({"index": index, "field": name, "code": "FIELD_NOT_PERMITTED"})
            elif value is not None:
                issue = _check_type(field, value)
                if issue:
                    problems.append({"index": index, "field": name, "code": issue})
        for field in fields:
            if field.required and field.name not in ("student_id",) and record.get(field.name) is None \
                    and (field.permission is None or access.allows(field.permission, school_id)):
                problems.append({"index": index, "field": field.name, "code": "REQUIRED_MISSING"})
        sid = record.get("student_id")
        if sid is not None and (not isinstance(sid, int) or isinstance(sid, bool) or sid not in visible):
            problems.append({"index": index, "field": "student_id", "code": "STUDENT_NOT_FOUND"})
        errors.extend(problems)
        if problems:
            invalid += 1
            dispositions.append("INVALID")
        else:
            dispositions.append("MATCHED_EXISTING" if sid is not None else "CANDIDATE_NEW_VIA_IMPORT")
    tenant_event(
        session, ctx, "student_exchange.validated", school,
        changes={"schema": schema.code, "version": schema.version, "received": len(records), "invalid": invalid},
        school_id=school_id,
    )
    return {"schema": schema.code, "version": schema.version, "fingerprint": schema.fingerprint(),
            "received": len(records), "valid": len(records) - invalid, "invalid": invalid,
            "dispositions": dispositions, "errors": errors, "applied": False}
