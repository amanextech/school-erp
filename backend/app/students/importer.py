"""Existing-student imports from CSV / XLSX (STU-008).

An import is a *job* (preview, then an explicit execution) over one uploaded file. What it never does:

* modify any student data while previewing;
* create a second kind of student: an imported student is an ordinary ``student`` with an INITIAL identity
  version and a school record whose origin is IMPORT, so every later service (register, enrollment, lifecycle,
  duplicates) sees it like any other;
* merge on a name, a date of birth or a phone number: a look-alike is a ``POSSIBLE_DUPLICATE`` row that stays
  unimported until a reviewer decides ``CREATE_NEW`` (with the duplicate-review permission and a reason) or ``SKIP``;
* create a user account, or invent history: a row that carries an academic placement is ``REQUIRES_REVIEW`` (this
  import does not create enrollments), and General Register numbers are reported, never issued (a register entry
  is established by its own gated workflow).

The file is parsed in memory and never stored. Row values are kept only until the job is finished, then cleared;
the job keeps counts, outcomes and codes. Audit payloads carry counts and ids, never names or numbers.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.academics.models import AcademicYear
from app.audit.events import tenant_event
from app.authz.context import AuthContext
from app.errors import CodedConflict, Conflict, InvalidInput, NotFound
from app.numbering.models import NumberingAllocation, NumberingCounter, NumberingScheme
from app.numbering.service import _TOKEN_RE
from app.students import duplicates
from app.students._scope import begin
from app.students.governance_models import StudentImportJob, StudentImportRow
from app.students.import_files import read_table
from app.students.models import Student, StudentIdentityVersion, StudentSchoolRecord
from app.students.register_models import StudentIdentifier
from app.students.service import _check_dob, _clean, _school_today, _utcnow

VIEW = "student_import.view"
UPLOAD = "student_import.upload"
EXECUTE = "student_import.execute"
REVIEW_DUPLICATES = "student_duplicate.review"
LEGACY_NUMBER = "student_identifier.correct"  # registering a number outside the scheme is the identifier exception

TARGETS = (
    "full_name", "given_name", "family_name", "date_of_birth", "admission_number", "gr_number", "joined_on",
    "academic_year", "class_name",
)
_TEXT_LIMITS = {
    "full_name": 160, "given_name": 100, "family_name": 100, "admission_number": 120, "gr_number": 120,
    "academic_year": 60, "class_name": 60,
}
_ISO_DATE = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})$")
_DMY_DATE = re.compile(r"^(\d{1,2})[/-](\d{1,2})[/-](\d{4})$")
_PLAIN_NUMBER = re.compile(r"^\d+(\.\d+)?$")
_NEGATIVE_NUMBER = re.compile(r"^-\d+(\.\d+)?$")
DATE_FORMATS = ("ISO", "DMY")


@dataclass(frozen=True)
class JobView:
    job: StudentImportJob
    outcomes: dict[str, int]
    replayed: bool = False
    legacy_number_rows: int = 0
    scheme_overlap_rows: int = 0
    excluded_columns: tuple[str, ...] = ()
    date_format: str = "ISO"


class _DateProblem(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


# --- parsing --------------------------------------------------------------------------------------------------------


def _clean_mapping(
    mapping: dict[str, str] | None, header: list[str], excluded: list[str] | None
) -> tuple[dict[str, str], list[str]]:
    """(target -> source column, excluded source columns). Every named column must be mapped or explicitly excluded."""
    by_lower = {h.lower(): h for h in header if h}
    if not mapping:
        mapping = {t: by_lower[t] for t in TARGETS if t in by_lower}
    result: dict[str, str] = {}
    for target, source in mapping.items():
        if target not in TARGETS:
            raise InvalidInput(f"Unknown import field: {target}.")
        if not isinstance(source, str) or source.lower() not in by_lower:
            raise InvalidInput(f"Column for {target} is not in the file.")
        result[target] = by_lower[source.lower()]
    if len(set(result.values())) != len(result.values()):
        raise InvalidInput("A column cannot be mapped to two fields.")
    if "full_name" not in result and not ("given_name" in result and "family_name" in result):
        raise InvalidInput("Map full_name, or both given_name and family_name.")
    skipped: list[str] = []
    for name in excluded or []:
        if not isinstance(name, str) or name.lower() not in by_lower:
            raise InvalidInput("An excluded column is not in the file.")
        column = by_lower[name.lower()]
        if column in result.values():
            raise InvalidInput(f"Column {column} cannot be both mapped and excluded.")
        if column not in skipped:
            skipped.append(column)
    loose = [h for h in header if h and h not in result.values() and h not in skipped]
    if loose:
        raise InvalidInput(
            "These columns are neither mapped nor excluded: " + ", ".join(loose)
            + ". Map each one or list it in excluded_columns; nothing is ignored silently."
        )
    return result, sorted(skipped)


def _date(value: str, date_format: str) -> date:
    """ISO ``YYYY-MM-DD`` always; ``DD/MM/YYYY`` only when the importer chose it. Never a bare number."""
    value = value.strip()
    iso = _ISO_DATE.match(value)
    try:
        if iso:
            return date(*(int(x) for x in iso.groups()))
        dmy = _DMY_DATE.match(value)
        if dmy:
            if date_format != "DMY":
                raise _DateProblem("DATE_FORMAT_NOT_SELECTED")
            d, m, y = (int(x) for x in dmy.groups())
            return date(y, m, d)
    except ValueError as exc:
        raise _DateProblem("INVALID") from exc
    if _PLAIN_NUMBER.match(value):  # a number is a date only when the spreadsheet cell itself says so
        raise _DateProblem("NUMERIC_DATE_NOT_ACCEPTED")
    raise _DateProblem("INVALID")


def _date_code(problem: _DateProblem, field: str) -> str:
    return f"INVALID_{field}" if problem.code == "INVALID" else f"{problem.code}_{field}"


def _unsafe(value: str) -> bool:
    """Formula-like text: a leading ``= + @ TAB``, or a ``-`` that does not start a plain negative number."""
    head = value[:1]
    if head in ("=", "+", "@", "\t", "\r"):
        return True
    return head == "-" and not _NEGATIVE_NUMBER.match(value)


def _parse_row(raw: dict[str, str], today: date, date_format: str = "ISO") -> tuple[dict[str, Any], list[str]]:
    data: dict[str, Any] = {}
    errors: list[str] = []
    for field, limit in _TEXT_LIMITS.items():
        if field not in raw:
            continue
        value = " ".join(raw[field].split())
        if not value:
            continue
        if _unsafe(value):
            errors.append(f"UNSAFE_{field.upper()}")
            continue
        if len(value) > limit:
            errors.append(f"TOO_LONG_{field.upper()}")
            continue
        data[field] = value
    if "full_name" not in data and not any(e.endswith("_FULL_NAME") for e in errors):
        if data.get("given_name") and data.get("family_name"):
            data["full_name"] = f"{data['given_name']} {data['family_name']}"
        else:
            errors.append("NAME_REQUIRED")
    dob = joined = None
    try:
        if raw.get("date_of_birth", "").strip():
            dob = _check_dob(_date(raw["date_of_birth"], date_format), today)
    except _DateProblem as problem:
        errors.append(_date_code(problem, "DATE_OF_BIRTH"))
    except InvalidInput:
        errors.append("INVALID_DATE_OF_BIRTH")
    try:
        if raw.get("joined_on", "").strip():
            joined = _date(raw["joined_on"], date_format)
            if joined > today or (dob is not None and joined < dob):
                errors.append("INVALID_JOINED_ON")
                joined = None
    except _DateProblem as problem:
        errors.append(_date_code(problem, "JOINED_ON"))
    if dob is not None:
        data["date_of_birth"] = dob.isoformat()
    if joined is not None:
        data["joined_on"] = joined.isoformat()
    return data, errors


# --- numbers ---------------------------------------------------------------------------------------------------------


def _number_taken(session: Session, organization_id: int, school_id: int, registry: str, value: str) -> bool:
    held = session.scalar(
        select(StudentIdentifier.id).where(
            StudentIdentifier.organization_id == organization_id,
            StudentIdentifier.school_id == school_id,
            StudentIdentifier.registry_type == registry,
            StudentIdentifier.identifier_value == value,
        )
    )
    if held is not None:
        return True
    return (
        session.scalar(
            select(NumberingAllocation.id).where(
                NumberingAllocation.organization_id == organization_id,
                NumberingAllocation.school_id == school_id,
                NumberingAllocation.reference_type == registry,
                NumberingAllocation.allocated_value == value,
            )
        )
        is not None
    )


def _scheme_pattern(scheme: NumberingScheme) -> re.Pattern[str]:
    """A regex that matches any value the scheme's format could produce, capturing the sequence."""
    parts: list[str] = []
    position = 0
    for token in _TOKEN_RE.finditer(scheme.format_pattern):
        parts.append(re.escape(scheme.format_pattern[position:token.start()]))
        name = token.group(0)
        if name == "{SEQ}":
            parts.append(r"(\d+)")
        elif name == "{PREFIX}":
            parts.append(re.escape(scheme.prefix))
        elif name == "{SUFFIX}":
            parts.append(re.escape(scheme.suffix))
        else:
            parts.append(r"[^\s]*?")
        position = token.end()
    parts.append(re.escape(scheme.format_pattern[position:]))
    return re.compile("^" + "".join(parts) + "$")


class _SchemeGuard:
    """Would an imported admission number be handed out later by the school's numbering scheme?

    The importer never changes the scheme, its counter or its start value and never skips a number: an imported value
    that lies inside the range the scheme still has to issue is refused, so a later allocation cannot collide."""

    def __init__(self, session: Session, organization_id: int, school_id: int, on: date) -> None:
        from app.students.register import effective_scheme

        self.scheme = effective_scheme(session, organization_id, school_id, "ADMISSION_NO", on)
        self.next_number = 0
        self.pattern: re.Pattern[str] | None = None
        if self.scheme is None or "{SEQ}" not in self.scheme.format_pattern:
            return
        self.pattern = _scheme_pattern(self.scheme)
        self.next_number = self.scheme.start_number
        if self.scheme.reset_policy == "NEVER":
            counters = session.scalars(
                select(NumberingCounter.next_number).where(
                    NumberingCounter.organization_id == organization_id,
                    NumberingCounter.scope_key == school_id,
                    NumberingCounter.reference_type == "ADMISSION_NO",
                    NumberingCounter.scheme_id == self.scheme.id,
                )
            ).all()
            if counters:
                self.next_number = min(counters)

    def overlaps(self, value: str) -> bool:
        if self.pattern is None:
            return False
        match = self.pattern.match(value)
        return match is not None and int(match.group(1)) >= self.next_number


# --- preview ---------------------------------------------------------------------------------------------------------


def _options(job: StudentImportJob) -> tuple[dict[str, str], list[str], str]:
    stored = json.loads(job.mapping_json)
    if "columns" in stored:
        return stored["columns"], stored.get("excluded", []), stored.get("date_format", "ISO")
    return stored, [], "ISO"


def _view(session: Session, job: StudentImportJob, *, replayed: bool = False) -> JobView:
    _, excluded, date_format = _options(job)
    codes = session.scalars(
        select(StudentImportRow.reason_codes).where(
            StudentImportRow.organization_id == job.organization_id, StudentImportRow.job_id == job.id
        )
    ).all()
    overlap = sum(1 for c in codes if "ADMISSION_NO_SCHEME_OVERLAP" in (c or ""))
    legacy = sum(1 for c in codes if "LEGACY_ADMISSION_NO" in (c or ""))
    return JobView(
        job, _counts(session, job), replayed=replayed, legacy_number_rows=legacy, scheme_overlap_rows=overlap,
        excluded_columns=tuple(excluded), date_format=date_format,
    )


def _counts(session: Session, job: StudentImportJob) -> dict[str, int]:
    rows = session.execute(
        select(StudentImportRow.outcome, func.count())
        .where(StudentImportRow.organization_id == job.organization_id, StudentImportRow.job_id == job.id)
        .group_by(StudentImportRow.outcome)
    ).all()
    return {outcome: count for outcome, count in rows}


def preview_import(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    *,
    raw: bytes,
    file_name: str | None,
    mapping: dict[str, str] | None,
    idempotency_key: str | None = None,
    excluded_columns: list[str] | None = None,
    date_format: str = "ISO",
) -> JobView:
    school, access = begin(session, ctx, organization_id, school_id, UPLOAD, write=True, lock_school=True)
    if date_format not in DATE_FORMATS:
        raise InvalidInput("date_format must be ISO (YYYY-MM-DD) or DMY (DD/MM/YYYY).")
    fmt, header, table = read_table(raw)
    columns, excluded = _clean_mapping(mapping, header, excluded_columns)
    if "admission_number" in columns:  # registering a number from outside the scheme is the identifier exception
        access.require(LEGACY_NUMBER, school_id)
    sha = hashlib.sha256(raw).hexdigest()
    mapping_json = json.dumps(
        {"columns": columns, "excluded": excluded, "date_format": date_format}, sort_keys=True
    )
    if idempotency_key is not None:
        key = _clean(idempotency_key, "idempotency_key", 64, required=True)
    else:
        key = hashlib.sha256((sha + mapping_json).encode()).hexdigest()
    existing = session.scalar(
        select(StudentImportJob).where(
            StudentImportJob.organization_id == organization_id,
            StudentImportJob.school_id == school_id,
            StudentImportJob.idempotency_key == key,
        )
    )
    if existing is not None:
        if existing.file_sha256 != sha:
            raise CodedConflict("That idempotency key belongs to a different file.", reason="IDEMPOTENCY_KEY_REUSED")
        return _view(session, existing, replayed=True)

    today = _school_today(school)
    has_year = session.scalar(
        select(AcademicYear.id).where(
            AcademicYear.organization_id == organization_id, AcademicYear.school_id == school_id
        ).limit(1)
    ) is not None
    job = StudentImportJob(
        organization_id=organization_id, school_id=school_id, idempotency_key=key, file_format=fmt,
        file_name=None,  # an original file name can carry a person's name: it is never stored
        file_sha256=sha, mapping_json=mapping_json, status="PREVIEWED", total_rows=len(table),
        created_by_user_id=ctx.actor_user_id,
    )
    session.add(job)
    session.flush()

    index = {name: header.index(source) for name, source in columns.items()}
    guard = _SchemeGuard(session, organization_id, school_id, today)
    width = len(header)
    seen_people: dict[tuple[str, str | None], int] = {}
    seen_numbers: dict[tuple[str, str], int] = {}
    outcomes: dict[str, int] = {}
    for number, cells in table:  # the row's own number in the file, whatever was blank above it
        data, errors = _parse_row({name: cells[i] for name, i in index.items()}, today, date_format)
        if any(c.strip() for c in cells[width:]):
            errors = [*errors, "ROW_TOO_WIDE"]  # a value past the last named column would be lost
        if any(c == "#INVALID_DATE" for c in cells):
            errors = [*errors, "INVALID_SPREADSHEET_DATE"]
        codes = list(errors)
        outcome = "INVALID" if errors else "VALID"
        if not errors:
            conflict = False
            for registry, field in (("ADMISSION_NO", "admission_number"), ("GR_NO", "gr_number")):
                value = data.get(field)
                if value is None:
                    continue
                if _number_taken(session, organization_id, school_id, registry, value):
                    codes.append(f"{registry}_TAKEN")
                    conflict = True
                elif registry == "ADMISSION_NO" and guard.overlaps(value):
                    codes.append("ADMISSION_NO_SCHEME_OVERLAP")
                    conflict = True
                elif (registry, value) in seen_numbers:
                    codes.append(f"{registry}_REPEATED_IN_FILE")
                    conflict = True
                else:
                    seen_numbers[(registry, value)] = number
            if "admission_number" in data and not conflict:
                codes.append("LEGACY_ADMISSION_NO")  # registered from the file: needs student_identifier.correct
            if "gr_number" in data and not conflict:
                codes.append("GR_NUMBER_NOT_ISSUED")  # informational: register entries have their own workflow
            if conflict:
                outcome = "NUMBER_CONFLICT"
            else:
                dob = date.fromisoformat(data["date_of_birth"]) if "date_of_birth" in data else None
                found = duplicates.find_candidates(session, organization_id, school_id, data["full_name"], dob)
                person = (duplicates.normalize(data["full_name"]), data.get("date_of_birth"))
                if found:
                    codes.append("POSSIBLE_DUPLICATE_OF_EXISTING")
                    outcome = "POSSIBLE_DUPLICATE"
                elif person in seen_people:
                    codes.append("POSSIBLE_DUPLICATE_IN_FILE")
                    outcome = "POSSIBLE_DUPLICATE"
                seen_people.setdefault(person, number)
                if outcome == "VALID" and ("academic_year" in data or "class_name" in data):
                    codes.append("ACADEMIC_CONFIG_MISSING" if not has_year else "PLACEMENT_NOT_IMPORTED")
                    outcome = "INVALID" if not has_year else "REQUIRES_REVIEW"
        outcomes[outcome] = outcomes.get(outcome, 0) + 1
        session.add(
            StudentImportRow(
                organization_id=organization_id, school_id=school_id, job_id=job.id, row_number=number,
                outcome=outcome, reason_codes=",".join(codes)[:400],
                data_json=json.dumps(data, sort_keys=True) if data else None,
                execution_status="PENDING",
            )
        )
    session.flush()
    tenant_event(
        session, ctx, "student_import_job.previewed", job,
        changes={"format": fmt, "rows": len(table), "outcomes": outcomes}, school_id=school_id,
    )
    return _view(session, job)


# --- reading ---------------------------------------------------------------------------------------------------------


def _job(session: Session, organization_id: int, school_id: int, job_id: int, *, for_update: bool = False):
    query = select(StudentImportJob).where(
        StudentImportJob.organization_id == organization_id,
        StudentImportJob.school_id == school_id,
        StudentImportJob.id == job_id,
    )
    if for_update:
        query = query.with_for_update()
    job = session.scalar(query)
    if job is None:
        raise NotFound("Import not found.")
    return job


def get_job(session: Session, ctx: AuthContext, organization_id: int, school_id: int, job_id: int) -> JobView:
    begin(session, ctx, organization_id, school_id, VIEW)
    job = _job(session, organization_id, school_id, job_id)
    return _view(session, job)


def list_jobs(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, *, limit: int, offset: int
) -> list[StudentImportJob]:
    begin(session, ctx, organization_id, school_id, VIEW)
    return list(
        session.scalars(
            select(StudentImportJob)
            .where(StudentImportJob.organization_id == organization_id, StudentImportJob.school_id == school_id)
            .order_by(StudentImportJob.id.desc()).limit(limit).offset(offset)
        )
    )


def list_rows(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    job_id: int,
    *,
    outcome: str | None,
    limit: int,
    offset: int,
) -> list[StudentImportRow]:
    """Row outcomes only: codes and statuses, never the values of the file."""
    begin(session, ctx, organization_id, school_id, VIEW)
    job = _job(session, organization_id, school_id, job_id)
    query = select(StudentImportRow).where(
        StudentImportRow.organization_id == organization_id, StudentImportRow.job_id == job.id
    )
    if outcome:
        query = query.where(StudentImportRow.outcome == outcome)
    return list(session.scalars(query.order_by(StudentImportRow.row_number).limit(limit).offset(offset)))


# --- review and execution --------------------------------------------------------------------------------------------


def decide_row(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    job_id: int,
    row_number: int,
    *,
    decision: str,
    reason: str,
) -> StudentImportRow:
    """A reviewer's decision on a row that needs one. ``CREATE_NEW`` says "this is a different person"."""
    _, access = begin(session, ctx, organization_id, school_id, EXECUTE, write=True)
    if decision not in ("CREATE_NEW", "SKIP"):
        raise InvalidInput("decision must be CREATE_NEW or SKIP.")
    clean_reason = _clean(reason, "reason", 240, required=True)
    job = _job(session, organization_id, school_id, job_id, for_update=True)
    if job.status != "PREVIEWED":
        raise CodedConflict("The import is already finished.", reason="IMPORT_FINISHED")
    row = session.scalar(
        select(StudentImportRow)
        .where(
            StudentImportRow.organization_id == organization_id, StudentImportRow.job_id == job.id,
            StudentImportRow.row_number == row_number,
        )
        .with_for_update()
    )
    if row is None:
        raise NotFound("Import row not found.")
    if row.outcome not in ("POSSIBLE_DUPLICATE", "REQUIRES_REVIEW"):
        raise CodedConflict("This row needs no decision.", reason="ROW_NOT_REVIEWABLE")
    if decision == "CREATE_NEW" and row.outcome == "POSSIBLE_DUPLICATE":
        access.require(REVIEW_DUPLICATES, school_id)
    row.decision = decision
    row.decision_reason = clean_reason
    row.decided_by_user_id = ctx.actor_user_id
    row.decided_at = _utcnow()
    session.flush()
    tenant_event(
        session, ctx, "student_import_job.row_decided", job,
        changes={"row": row_number, "decision": decision}, school_id=school_id,
    )
    return row


def cancel_job(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, job_id: int
) -> JobView:
    begin(session, ctx, organization_id, school_id, EXECUTE, write=True)
    job = _job(session, organization_id, school_id, job_id, for_update=True)
    if job.status == "CANCELLED":
        return _view(session, job)
    if job.status != "PREVIEWED":
        raise CodedConflict("The import is already finished.", reason="IMPORT_FINISHED")
    job.status = "CANCELLED"
    _purge(session, job)
    session.flush()
    tenant_event(session, ctx, "student_import_job.cancelled", job, school_id=school_id)
    return _view(session, job)


def _purge(session: Session, job: StudentImportJob) -> None:
    for row in session.scalars(
        select(StudentImportRow).where(
            StudentImportRow.organization_id == job.organization_id, StudentImportRow.job_id == job.id,
            StudentImportRow.data_json.is_not(None),
        )
    ):
        row.data_json = None
    job.purged_at = _utcnow()


def execute_import(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, job_id: int
) -> JobView:
    school, access = begin(session, ctx, organization_id, school_id, EXECUTE, write=True, lock_school=True)
    job = _job(session, organization_id, school_id, job_id, for_update=True)
    if job.status != "PREVIEWED":  # a retry or a parallel call finds the finished result and changes nothing
        return _view(session, job, replayed=True)
    if "admission_number" in _options(job)[0]:
        access.require(LEGACY_NUMBER, school_id)  # whoever executes also answers for the legacy numbers
    today = _school_today(school)
    guard = _SchemeGuard(session, organization_id, school_id, today)
    rows = list(
        session.scalars(
            select(StudentImportRow)
            .where(StudentImportRow.organization_id == organization_id, StudentImportRow.job_id == job.id)
            .order_by(StudentImportRow.row_number).with_for_update()
        )
    )
    imported = failed = skipped = 0
    for row in rows:
        if row.execution_status != "PENDING":
            continue
        code = _skip_code(row)
        if code is not None:
            row.execution_status, row.execution_code = "SKIPPED", code
            skipped += 1
            continue
        try:
            with session.begin_nested():
                status_code = _import_row(session, ctx, job, row, today, guard)
        except (IntegrityError, Conflict, InvalidInput) as exc:
            row.execution_status = "FAILED"
            row.execution_code = (getattr(exc, "reason", None) or "ROW_REJECTED")[:40]
            failed += 1
            continue
        if status_code.startswith("SKIPPED"):
            row.execution_status, row.execution_code = "SKIPPED", status_code[8:]
            skipped += 1
        else:
            row.execution_code = status_code
            imported += 1
        row.executed_at = _utcnow()
    job.imported_count, job.failed_count, job.skipped_count = imported, failed, skipped
    job.status = "COMPLETED_WITH_ERRORS" if failed else "COMPLETED"
    job.executed_by_user_id = ctx.actor_user_id
    job.executed_at = _utcnow()
    _purge(session, job)
    session.flush()
    tenant_event(
        session, ctx, "student_import_job.executed", job,
        changes={"imported": imported, "failed": failed, "skipped": skipped}, school_id=school_id,
    )
    return _view(session, job)


def _skip_code(row: StudentImportRow) -> str | None:
    if row.outcome in ("INVALID", "NUMBER_CONFLICT"):
        return row.outcome
    if row.outcome in ("POSSIBLE_DUPLICATE", "REQUIRES_REVIEW"):
        if row.decision is None:
            return "REVIEW_PENDING"
        if row.decision == "SKIP":
            return "SKIPPED_BY_REVIEWER"
    return None


def _import_row(
    session: Session, ctx: AuthContext, job: StudentImportJob, row: StudentImportRow, today: date, guard: _SchemeGuard
) -> str:
    data = json.loads(row.data_json or "{}")
    if not data.get("full_name"):
        raise InvalidInput("Row data is no longer available.")
    org, school_id = job.organization_id, job.school_id
    dob = date.fromisoformat(data["date_of_birth"]) if "date_of_birth" in data else None
    # The world may have changed since the preview: check again under the school lock.
    admission = data.get("admission_number")
    if admission and _number_taken(session, org, school_id, "ADMISSION_NO", admission):
        raise CodedConflict("Admission number already issued.", reason="ADMISSION_NO_TAKEN")
    if admission and guard.overlaps(admission):
        raise CodedConflict("Admission number lies in the range the scheme still issues.", reason="ADMISSION_NO_SCHEME_OVERLAP")
    found = duplicates.find_candidates(session, org, school_id, data["full_name"], dob)
    if found and not (row.decision == "CREATE_NEW" and row.outcome == "POSSIBLE_DUPLICATE"):
        return "SKIPPED:DUPLICATE_SINCE_PREVIEW"
    started = date.fromisoformat(data["joined_on"]) if "joined_on" in data else today
    student = Student(
        organization_id=org, origin_school_id=school_id, status="ACTIVE", created_by_user_id=ctx.actor_user_id
    )
    session.add(student)
    session.flush()
    record = StudentSchoolRecord(
        organization_id=org, student_id=student.id, school_id=school_id, status="ACTIVE", origin="IMPORT",
        started_on=started, created_by_user_id=ctx.actor_user_id,
    )
    session.add_all(
        [
            StudentIdentityVersion(
                organization_id=org, student_id=student.id, version_number=1, full_name=data["full_name"],
                given_name=data.get("given_name"), family_name=data.get("family_name"), date_of_birth=dob,
                change_kind="INITIAL", changed_by_user_id=ctx.actor_user_id,
            ),
            record,
        ]
    )
    session.flush()
    if admission:
        legacy = StudentIdentifier(
            organization_id=org, school_id=school_id, student_id=student.id,
            student_school_record_id=record.id, registry_type="ADMISSION_NO", identifier_value=admission,
            status="CURRENT", source="MANUAL", effective_on=started,
            reason=f"Legacy number from import {job.id} row {row.row_number}", issued_by_user_id=ctx.actor_user_id,
        )
        session.add(legacy)
        session.flush()
        tenant_event(  # the value itself stays out of the audit trail; the identifier row holds it
            session, ctx, "student_identifier.legacy_registered", legacy,
            changes={"import_job_id": job.id, "row": row.row_number, "registry": "ADMISSION_NO"}, school_id=school_id,
        )
    if found:
        duplicates.record_not_duplicate(session, ctx, school_id, student, found, row.decision_reason or "Reviewed")
    row.student_id, row.record_id, row.execution_status = student.id, record.id, "IMPORTED"
    session.flush()
    tenant_event(
        session, ctx, "student.created", student,
        changes={"school_id": school_id, "identity_version": 1, "import_job_id": job.id}, school_id=school_id,
    )
    return "IMPORTED_GR_NOT_ISSUED" if data.get("gr_number") else "IMPORTED"


def import_provenance(session: Session, organization_id: int, record_ids: list[int]) -> dict[int, tuple[int, int]]:
    """record id -> (job id, row number) for school records created by an import."""
    if not record_ids:
        return {}
    rows = session.execute(
        select(StudentImportRow.record_id, StudentImportRow.job_id, StudentImportRow.row_number).where(
            StudentImportRow.organization_id == organization_id, StudentImportRow.record_id.in_(record_ids)
        )
    ).all()
    return {r[0]: (r[1], r[2]) for r in rows}


__all__ = ["JobView", "preview_import", "execute_import", "decide_row", "cancel_job", "get_job", "list_jobs",
           "list_rows", "import_provenance", "datetime"]
