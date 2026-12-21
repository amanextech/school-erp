"""Services for SCH-034: Bulk Master Data Import & Export (reusable CSV adapter architecture)."""

from __future__ import annotations

import csv
from datetime import date, datetime, timezone
import hashlib
import io
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.academics import extended_service as ext_svc
from app.academics import service as acad_svc
from app.academics.extended_models import SUBJECT_CATEGORIES, AcademicSubject, TeachingMedium
from app.academics.extended_service import _enforce_school_ctx, _require_school
from app.academics.models import (
    ACTIVE,
    ARCHIVED,
    AcademicClass,
    AcademicDepartment,
    AcademicLevel,
    AcademicSection,
    AcademicStream,
    SchoolAcademicConfig,
)
from app.audit.events import tenant_event
from app.authz.access import lock_organization, resolve
from app.authz.context import AuthContext
from app.bulk_data.models import BulkImportBatch
from app.validation import code_value
from app.errors import Conflict, InvalidInput, NotFound
from app.facilities import service as fac_svc
from app.facilities.models import CampusBuilding, CampusFacility, CampusFloor
from app.organizations.models import Campus, Organization, SchoolCampusAssignment
from app.organizations.timezones import local_date_for_timezone

MAX_IMPORT_BYTES = 2 * 1024 * 1024  # 2 MiB implementation safeguard
MAX_IMPORT_ROWS = 2000
MAX_IMPORT_COLS = 32
MAX_FIELD_LEN = 500
TEMPLATE_VERSION = "1.0"
DUPLICATE_MODES = frozenset({"FAIL_ON_DUPLICATE", "SKIP_EXISTING"})
PROTECTED_OWNERSHIP_COLS = frozenset(
    {"organization_id", "school_id", "id", "row_version", "created_at", "updated_at", "created_by_user_id"}
)
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r", "\uff1d", "\uff0b", "\uff0d", "\uff20")


def _csv_safe(value: Any) -> str:
    """Neutralize spreadsheet formula injection including leading whitespace/control chars before triggers."""
    if value is None:
        return ""
    text_val = str(value)
    if not text_val:
        return ""
    stripped = text_val.lstrip(" \t\r\n\u200b\ufeff")
    if text_val[0] in _FORMULA_PREFIXES or ord(text_val[0]) < 32 or (
        stripped and stripped[0] in ("=", "+", "-", "@", "\uff1d", "\uff0b", "\uff0d", "\uff20")
    ):
        return "'" + text_val
    return text_val


TEMPLATES: dict[str, dict[str, Any]] = {
    "TEACHING_MEDIUM": {
        "entity_type": "TEACHING_MEDIUM",
        "template_version": TEMPLATE_VERSION,
        "formats": ["CSV"],
        "required_columns": ["medium_code", "name"],
        "optional_columns": ["description", "is_default"],
        "required_permission": "academic.manage",
        "export_permission": "academic.view",
        "example_row": {"medium_code": "EN", "name": "English", "description": "English Medium", "is_default": "true"},
    },
    "ACADEMIC_DEPARTMENT": {
        "entity_type": "ACADEMIC_DEPARTMENT",
        "template_version": TEMPLATE_VERSION,
        "formats": ["CSV"],
        "required_columns": ["department_code", "name"],
        "optional_columns": ["description"],
        "required_permission": "academic.manage",
        "export_permission": "academic.view",
        "example_row": {"department_code": "SCI", "name": "Science Department", "description": "Physics, Chemistry, Biology"},
    },
    "ACADEMIC_SUBJECT": {
        "entity_type": "ACADEMIC_SUBJECT",
        "template_version": TEMPLATE_VERSION,
        "formats": ["CSV"],
        "required_columns": ["subject_code", "name"],
        "optional_columns": ["category", "description", "department_code"],
        "required_permission": "academic.manage",
        "export_permission": "academic.view",
        "example_row": {"subject_code": "PHY", "name": "Physics", "category": "CORE", "description": "Senior Physics", "department_code": "SCI"},
    },
    "CAMPUS_BUILDING": {
        "entity_type": "CAMPUS_BUILDING",
        "template_version": TEMPLATE_VERSION,
        "formats": ["CSV"],
        "required_columns": ["campus_code", "building_code", "name"],
        "optional_columns": ["description"],
        "required_permission": "campus.manage",
        "export_permission": "campus.view",
        "example_row": {"campus_code": "MAIN", "building_code": "BLK_A", "name": "Main Academic Block", "description": "Primary & Secondary"},
    },
    "CAMPUS_FLOOR": {
        "entity_type": "CAMPUS_FLOOR",
        "template_version": TEMPLATE_VERSION,
        "formats": ["CSV"],
        "required_columns": ["campus_code", "building_code", "floor_code", "label"],
        "optional_columns": ["display_order"],
        "required_permission": "campus.manage",
        "export_permission": "campus.view",
        "example_row": {"campus_code": "MAIN", "building_code": "BLK_A", "floor_code": "G", "label": "Ground Floor", "display_order": "0"},
    },
    "CAMPUS_FACILITY": {
        "entity_type": "CAMPUS_FACILITY",
        "template_version": TEMPLATE_VERSION,
        "formats": ["CSV"],
        "required_columns": ["campus_code", "facility_code", "name", "facility_type"],
        "optional_columns": ["building_code", "floor_code", "description", "physical_capacity"],
        "required_permission": "campus.manage",
        "export_permission": "campus.view",
        "example_row": {
            "campus_code": "MAIN",
            "facility_code": "RM101",
            "name": "Classroom 101",
            "facility_type": "CLASSROOM",
            "building_code": "BLK_A",
            "floor_code": "G",
            "description": "Standard room",
            "physical_capacity": "40",
        },
    },
}

# SCH-034 / F-50: configuration-scoped academic hierarchy. Each row names its destination
# configuration by config_code; the configuration must be editable (not ARCHIVED, not
# locked for history), which the academic services enforce for every row.
_HIERARCHY = {
    "ACADEMIC_LEVEL": {
        "required_columns": ["config_code", "level_code", "name"],
        "optional_columns": ["parent_level_code", "display_order", "effective_from", "effective_to"],
        "example_row": {"config_code": "CFG26", "level_code": "PRI", "name": "Primary", "parent_level_code": "", "display_order": "1", "effective_from": "", "effective_to": ""},
    },
    "ACADEMIC_STREAM": {
        "required_columns": ["config_code", "stream_code", "name"],
        "optional_columns": ["department_code", "display_order"],
        "example_row": {"config_code": "CFG26", "stream_code": "SCI", "name": "Science", "department_code": "SCI", "display_order": "1"},
    },
    "ACADEMIC_CLASS": {
        "required_columns": ["config_code", "class_code", "name"],
        "optional_columns": ["level_code", "department_code", "display_order", "allows_streams", "effective_from", "effective_to"],
        "example_row": {"config_code": "CFG26", "class_code": "G1", "name": "Grade 1", "level_code": "PRI", "department_code": "", "display_order": "1", "allows_streams": "false", "effective_from": "", "effective_to": ""},
    },
    "ACADEMIC_SECTION": {
        "required_columns": ["config_code", "class_code", "section_code", "name"],
        "optional_columns": ["stream_code", "display_order", "capacity", "effective_from", "effective_to"],
        "example_row": {"config_code": "CFG26", "class_code": "G1", "section_code": "A", "name": "Grade 1 A", "stream_code": "", "display_order": "1", "capacity": "40", "effective_from": "", "effective_to": ""},
    },
}
for _key, _spec in _HIERARCHY.items():
    TEMPLATES[_key] = {
        "entity_type": _key,
        "template_version": TEMPLATE_VERSION,
        "formats": ["CSV"],
        "required_permission": "academic.manage",
        "export_permission": "academic.view",
        **_spec,
    }
HIERARCHY_ENTITIES = frozenset(_HIERARCHY)

UNSUPPORTED_ENTITIES: dict[str, str] = {
    "USER_ACCOUNT": "Identity and credential onboarding requires dedicated invitation/authentication workflows.",
    "ROLE_ASSIGNMENT": "Authorization grants require delegation-ceiling and governance checks.",
    "GOVERNING_PRINCIPAL": "Governing Principal appointments are reserved Trust governance operations.",
    "SCHOOL_REGULATORY_PROFILE": "Regulatory claims require verification and evidence workflows.",
    "STUDENT": "Student Management is outside School Foundation scope.",
    "FEE_SCHEDULE": "Student Fee Management is outside School Foundation scope.",
}


def canonical_entity_type(entity_type: str) -> str:
    """The validated template key; never echoes caller text (F-41)."""
    key = entity_type.strip().upper()
    if key not in TEMPLATES:
        raise InvalidInput("Unsupported entity_type.")
    return key


# R2: bulk operations touch many resources of one kind and cannot be confined to unrestricted
# ones, so a resource-level DENY of the governing permission makes them fail closed.
_ENTITY_RESOURCE_SCOPES: dict[str, frozenset[str]] = {
    "ACADEMIC_DEPARTMENT": frozenset({"DEPARTMENT"}),
    "CAMPUS_BUILDING": frozenset({"CAMPUS"}),
    "CAMPUS_FLOOR": frozenset({"CAMPUS"}),
    "CAMPUS_FACILITY": frozenset({"CAMPUS"}),
}


def _require_bulk_unconfined(access, key: str, permission: str, school_id: int) -> None:
    scopes = _ENTITY_RESOURCE_SCOPES.get(key)
    if scopes:
        access.require_unconfined(permission, scopes, school_id)


def require_catalogue_access(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    entity_type: str | None = None,
) -> None:
    """The entity catalogue and templates belong to a School: the caller needs the same
    read access there as for the data itself."""
    _enforce_school_ctx(ctx, school_id)
    access = resolve(session, ctx)
    spec = TEMPLATES.get(entity_type.strip().upper()) if entity_type else None
    if spec is not None:
        access.require(spec["export_permission"], school_id)
        _require_bulk_unconfined(access, spec["entity_type"], spec["export_permission"], school_id)
    elif not (access.allows("academic.view", school_id) or access.allows("campus.view", school_id)):
        access.require("academic.view", school_id)
    _require_school(session, organization_id, school_id, require_active=False)


def list_supported_entities() -> dict[str, Any]:
    return {
        "supported": [
            {
                "entity_type": spec["entity_type"],
                "template_version": spec["template_version"],
                "formats": spec["formats"],
                "required_columns": spec["required_columns"],
                "optional_columns": spec["optional_columns"],
                "required_permission": spec["required_permission"],
            }
            for spec in TEMPLATES.values()
        ],
        "unsupported": UNSUPPORTED_ENTITIES,
        "limits": {
            "max_file_bytes": MAX_IMPORT_BYTES,
            "max_rows": MAX_IMPORT_ROWS,
            "max_columns": MAX_IMPORT_COLS,
            "max_field_length": MAX_FIELD_LEN,
            "synchronous_execution": True,
        },
    }


def get_template(entity_type: str) -> dict[str, Any]:
    key = entity_type.strip().upper()
    if key not in TEMPLATES:
        raise NotFound("Unsupported bulk entity_type.")
    spec = TEMPLATES[key]
    cols = spec["required_columns"] + spec["optional_columns"]
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=cols, lineterminator="\n")
    writer.writeheader()
    writer.writerow(spec["example_row"])
    return {**spec, "sample_csv": buf.getvalue()}


def _parse_csv_bytes(raw_bytes: bytes, entity_type: str, template_version: str) -> tuple[str, list[dict[str, str]]]:
    if template_version.strip() != TEMPLATE_VERSION:
        raise InvalidInput(f"Unsupported template_version '{template_version}'; expected '{TEMPLATE_VERSION}'.")
    if len(raw_bytes) > MAX_IMPORT_BYTES:
        raise InvalidInput(f"Import file exceeds {MAX_IMPORT_BYTES} bytes limit.")
    if b"\x00" in raw_bytes:
        raise InvalidInput("Binary or NUL-byte content is not valid CSV.")
    try:
        text_data = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise InvalidInput("CSV file must be UTF-8 encoded.") from exc

    reader = csv.reader(io.StringIO(text_data), strict=True)
    try:
        header = next(reader)
    except StopIteration as exc:
        raise InvalidInput("CSV file is empty.") from exc
    except csv.Error as exc:
        raise InvalidInput("Malformed CSV header.") from exc

    clean_header = [h.strip() for h in header]
    if len(clean_header) > MAX_IMPORT_COLS:
        raise InvalidInput(f"CSV exceeds maximum {MAX_IMPORT_COLS} columns.")
    if len(set(clean_header)) != len(clean_header):
        raise InvalidInput("CSV header contains duplicate column names.")

    protected_found = [h for h in clean_header if h.lower() in PROTECTED_OWNERSHIP_COLS]
    if protected_found:
        raise InvalidInput(f"Protected ownership columns are not permitted in import files: {', '.join(protected_found)}.")

    spec = TEMPLATES[entity_type]
    allowed = set(spec["required_columns"]) | set(spec["optional_columns"])
    unknown = [h for h in clean_header if h not in allowed]
    if unknown:
        raise InvalidInput(f"Unsupported columns for {entity_type}: {', '.join(unknown)}.")
    missing_req = [c for c in spec["required_columns"] if c not in clean_header]
    if missing_req:
        raise InvalidInput(f"Missing required columns for {entity_type}: {', '.join(missing_req)}.")

    rows: list[dict[str, str]] = []
    try:
        for raw_row in reader:
            if not any(cell.strip() for cell in raw_row):
                continue
            if len(rows) >= MAX_IMPORT_ROWS:
                raise InvalidInput(f"CSV exceeds maximum {MAX_IMPORT_ROWS} data rows.")
            if len(raw_row) > len(clean_header):
                raise InvalidInput(f"Row {len(rows) + 2} has more columns than header.")
            padded = raw_row + [""] * (len(clean_header) - len(raw_row))
            row_dict: dict[str, str] = {}
            for col, val in zip(clean_header, padded):
                v = val.strip()
                if len(v) > MAX_FIELD_LEN:
                    raise InvalidInput(f"Row {len(rows) + 2} column '{col}' exceeds {MAX_FIELD_LEN} characters.")
                row_dict[col] = v
            rows.append(row_dict)
    except csv.Error as exc:
        raise InvalidInput("Malformed CSV content.") from exc

    if not rows:
        raise InvalidInput("CSV file contains no data rows.")
    digest = hashlib.sha256(raw_bytes).hexdigest()
    return digest, rows


def _parse_bool(val: str, default: bool = False) -> bool:
    if not val:
        return default
    low = val.strip().lower()
    if low in ("1", "true", "yes", "y"):
        return True
    if low in ("0", "false", "no", "n"):
        return False
    raise InvalidInput(f"Invalid boolean value '{val}'.")


def _school_campuses_by_code(session: Session, organization_id: int, school_id: int) -> dict[str, Campus]:
    school = _require_school(session, organization_id, school_id, require_active=False)
    org = session.get(Organization, organization_id)
    today = local_date_for_timezone(school.timezone or (org.timezone if org is not None else "Asia/Kolkata"))
    rows = session.scalars(
        select(Campus)
        .join(
            SchoolCampusAssignment,
            (SchoolCampusAssignment.organization_id == Campus.organization_id)
            & (SchoolCampusAssignment.campus_id == Campus.id),
        )
        .where(
            Campus.organization_id == organization_id,
            Campus.status == ACTIVE,
            SchoolCampusAssignment.school_id == school_id,
            SchoolCampusAssignment.status == ACTIVE,
            SchoolCampusAssignment.starts_on <= today,
            (SchoolCampusAssignment.ends_on.is_(None)) | (SchoolCampusAssignment.ends_on > today),
        )
    ).all()
    return {c.campus_code.upper(): c for c in rows if c.campus_code}


def _parse_int(val: str, field: str, *, minimum: int | None = None) -> int | None:
    if not val:
        return None
    try:
        out = int(val)
    except ValueError as exc:
        raise InvalidInput(f"{field} must be an integer.") from exc
    if minimum is not None and out < minimum:
        raise InvalidInput(f"{field} must be at least {minimum}.")
    return out


def _parse_date(val: str, field: str) -> date | None:
    if not val:
        return None
    try:
        return date.fromisoformat(val)
    except ValueError as exc:
        raise InvalidInput(f"{field} must be an ISO date (YYYY-MM-DD).") from exc


def _plan_hierarchy_rows(
    session: Session, organization_id: int, school_id: int, entity_type: str, rows: list[dict[str, str]]
) -> dict[str, Any]:
    """F-50: validate hierarchy rows against configuration identity, editability, parent
    codes (existing or earlier in the same file) and duplicates. Ids are resolved again
    at execution, after earlier rows of the same file have been created."""
    errors: list[dict[str, Any]] = []
    valid_rows: list[dict[str, Any]] = []
    duplicate_rows: list[dict[str, Any]] = []
    configs = {
        c.config_code.upper(): c
        for c in session.scalars(
            select(SchoolAcademicConfig).where(
                SchoolAcademicConfig.organization_id == organization_id,
                SchoolAcademicConfig.school_id == school_id,
            )
        ).all()
    }

    def codes(model: Any, attr: str, cfg_id: int, **extra: Any) -> set[str]:
        stmt = select(getattr(model, attr)).where(
            model.organization_id == organization_id,
            model.school_id == school_id,
            model.config_id == cfg_id,
        )
        for k, v in extra.items():
            stmt = stmt.where(getattr(model, k) == v)
        return {c.upper() for c in session.scalars(stmt).all()}

    depts = {
        d.department_code.upper()
        for d in session.scalars(
            select(AcademicDepartment).where(
                AcademicDepartment.organization_id == organization_id,
                AcademicDepartment.school_id == school_id,
                AcademicDepartment.status == ACTIVE,
            )
        ).all()
    }
    seen: set[tuple[str, ...]] = set()
    code_col = {
        "ACADEMIC_LEVEL": "level_code",
        "ACADEMIC_STREAM": "stream_code",
        "ACADEMIC_CLASS": "class_code",
        "ACADEMIC_SECTION": "section_code",
    }[entity_type]
    for idx, r in enumerate(rows, start=2):
        cfg = configs.get(r["config_code"].upper())
        if cfg is None:
            errors.append({"row_number": idx, "field": "config_code", "error_code": "MISSING_REF", "message": "Academic configuration not found for this School."})
            continue
        if cfg.status == ARCHIVED or cfg.is_locked_for_history:
            errors.append({"row_number": idx, "field": "config_code", "error_code": "CONFIG_LOCKED", "message": "Academic configuration is archived or locked for history; create a new version."})
            continue
        code = r[code_col].upper()
        name = r["name"]
        if not code or not name:
            errors.append({"row_number": idx, "field": f"{code_col}/name", "error_code": "REQUIRED", "message": f"{code_col} and name are required."})
            continue
        try:
            order = _parse_int(r.get("display_order", ""), "display_order", minimum=0)
            item: dict[str, Any] = {
                "row_number": idx,
                "config_id": cfg.id,
                "config_code": cfg.config_code.upper(),
                "code": code,
                "name": name,
                "display_order": 1 if order is None else order,  # D-07: 0 is a real value
            }
            if entity_type in ("ACADEMIC_LEVEL", "ACADEMIC_CLASS", "ACADEMIC_SECTION"):
                item["effective_from"] = _parse_date(r.get("effective_from", ""), "effective_from")
                item["effective_to"] = _parse_date(r.get("effective_to", ""), "effective_to")
            if entity_type == "ACADEMIC_CLASS":
                item["allows_streams"] = _parse_bool(r.get("allows_streams", ""), default=False)
            if entity_type == "ACADEMIC_SECTION":
                item["capacity"] = _parse_int(r.get("capacity", ""), "capacity", minimum=1)
        except InvalidInput as exc:
            errors.append({"row_number": idx, "field": "value", "error_code": "INVALID_VALUE", "message": str(exc)})
            continue

        parent_err = None
        if entity_type == "ACADEMIC_LEVEL":
            parent = (r.get("parent_level_code") or "").upper()
            if parent and parent != code and parent not in codes(AcademicLevel, "level_code", cfg.id) and (cfg.config_code.upper(), parent) not in seen:
                parent_err = ("parent_level_code", f"Parent level '{parent}' not found earlier in this file or configuration.")
            if parent == code:
                parent_err = ("parent_level_code", "A level cannot be its own parent.")
            item["parent_level_code"] = parent or None
            key = (cfg.config_code.upper(), code)
            existing = codes(AcademicLevel, "level_code", cfg.id)
        elif entity_type == "ACADEMIC_STREAM":
            dept = (r.get("department_code") or "").upper()
            if dept and dept not in depts:
                parent_err = ("department_code", f"Active department '{dept}' not found.")
            item["department_code"] = dept or None
            key = (cfg.config_code.upper(), code)
            existing = codes(AcademicStream, "stream_code", cfg.id)
        elif entity_type == "ACADEMIC_CLASS":
            lvl = (r.get("level_code") or "").upper()
            dept = (r.get("department_code") or "").upper()
            if lvl and lvl not in codes(AcademicLevel, "level_code", cfg.id):
                parent_err = ("level_code", f"Level '{lvl}' not found in configuration '{cfg.config_code}'.")
            elif dept and dept not in depts:
                parent_err = ("department_code", f"Active department '{dept}' not found.")
            item["level_code"] = lvl or None
            item["department_code"] = dept or None
            key = (cfg.config_code.upper(), code)
            existing = codes(AcademicClass, "class_code", cfg.id)
        else:  # ACADEMIC_SECTION
            cls_code = r["class_code"].upper()
            stream = (r.get("stream_code") or "").upper()
            cls = session.scalar(
                select(AcademicClass).where(
                    AcademicClass.organization_id == organization_id,
                    AcademicClass.school_id == school_id,
                    AcademicClass.config_id == cfg.id,
                    AcademicClass.class_code == cls_code,
                )
            )
            if cls is None:
                parent_err = ("class_code", f"Class '{cls_code}' not found in configuration '{cfg.config_code}'.")
            elif stream and stream not in codes(AcademicStream, "stream_code", cfg.id):
                parent_err = ("stream_code", f"Stream '{stream}' not found in configuration '{cfg.config_code}'.")
            elif stream and not cls.allows_streams:
                parent_err = ("stream_code", f"Class '{cls_code}' does not allow streams.")
            item["class_code"] = cls_code
            item["stream_code"] = stream or None
            key = (cfg.config_code.upper(), cls_code, code)
            existing = codes(AcademicSection, "section_code", cfg.id, class_id=cls.id) if cls is not None else set()
        if parent_err:
            errors.append({"row_number": idx, "field": parent_err[0], "error_code": "MISSING_REF", "message": parent_err[1]})
            continue
        if key in seen:
            errors.append({"row_number": idx, "field": code_col, "error_code": "IN_FILE_DUPLICATE", "message": f"Duplicate {code_col} '{code}' in file."})
            continue
        seen.add(key)
        if code in existing:
            duplicate_rows.append({"row_number": idx, "key": "/".join(key)})
            continue
        valid_rows.append(item)
    return {"total_rows": len(rows), "valid_rows": valid_rows, "duplicate_rows": duplicate_rows, "errors": errors}


def _execute_hierarchy_row(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, entity_type: str, item: dict[str, Any]
) -> None:
    """Create one hierarchy row through the authoritative academic service, joining the
    import transaction (same validation, locking, lifecycle checks and audit)."""
    cfg_id = item["config_id"]

    def ref(model: Any, attr: str, code: str | None, **extra: Any) -> int | None:
        if not code:
            return None
        stmt = select(model.id).where(
            model.organization_id == organization_id,
            model.school_id == school_id,
            getattr(model, attr) == code,
        )
        if model is not AcademicDepartment:
            stmt = stmt.where(model.config_id == cfg_id)
        for k, v in extra.items():
            stmt = stmt.where(getattr(model, k) == v)
        found = session.scalar(stmt)
        if found is None:
            raise InvalidInput(f"Row {item['row_number']}: reference '{code}' not found.")
        return found

    common = dict(in_transaction_ctx=ctx)
    uid = ctx.actor_user_id
    if entity_type == "ACADEMIC_LEVEL":
        acad_svc.create_level_for_user(
            session, uid, organization_id, school_id, cfg_id,
            level_code=item["code"], name=item["name"],
            parent_level_id=ref(AcademicLevel, "level_code", item["parent_level_code"]),
            display_order=item["display_order"], effective_from=item["effective_from"],
            effective_to=item["effective_to"], **common,
        )
    elif entity_type == "ACADEMIC_STREAM":
        acad_svc.create_stream_for_user(
            session, uid, organization_id, school_id, cfg_id,
            stream_code=item["code"], name=item["name"],
            department_id=ref(AcademicDepartment, "department_code", item["department_code"]),
            display_order=item["display_order"], **common,
        )
    elif entity_type == "ACADEMIC_CLASS":
        acad_svc.create_class_for_user(
            session, uid, organization_id, school_id, cfg_id,
            class_code=item["code"], name=item["name"],
            level_id=ref(AcademicLevel, "level_code", item["level_code"]),
            department_id=ref(AcademicDepartment, "department_code", item["department_code"]),
            display_order=item["display_order"], allows_streams=item["allows_streams"],
            effective_from=item["effective_from"], effective_to=item["effective_to"], **common,
        )
    else:
        acad_svc.create_section_for_user(
            session, uid, organization_id, school_id, cfg_id,
            class_id=ref(AcademicClass, "class_code", item["class_code"]),
            section_code=item["code"], name=item["name"],
            stream_id=ref(AcademicStream, "stream_code", item["stream_code"]),
            display_order=item["display_order"], capacity=item["capacity"],
            effective_from=item["effective_from"], effective_to=item["effective_to"], **common,
        )


def _validate_and_plan_rows(
    session: Session,
    organization_id: int,
    school_id: int,
    entity_type: str,
    rows: list[dict[str, str]],
) -> dict[str, Any]:
    if entity_type in HIERARCHY_ENTITIES:
        return _plan_hierarchy_rows(session, organization_id, school_id, entity_type, rows)
    errors: list[dict[str, Any]] = []
    valid_rows: list[dict[str, Any]] = []
    duplicate_rows: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, ...]] = set()

    if entity_type == "TEACHING_MEDIUM":
        existing = {
            m.medium_code.upper()
            for m in session.scalars(
                select(TeachingMedium).where(
                    TeachingMedium.organization_id == organization_id,
                    TeachingMedium.school_id == school_id,
                )
            ).all()
        }
        for idx, r in enumerate(rows, start=2):
            code = r["medium_code"].upper()
            name = r["name"]
            if not code or not name:
                errors.append({"row_number": idx, "field": "medium_code/name", "error_code": "REQUIRED", "message": "medium_code and name are required."})
                continue
            try:
                is_def = _parse_bool(r.get("is_default", ""), default=False)
            except InvalidInput as exc:
                errors.append({"row_number": idx, "field": "is_default", "error_code": "INVALID_BOOL", "message": str(exc)})
                continue
            key = (code,)
            if key in seen_keys:
                errors.append({"row_number": idx, "field": "medium_code", "error_code": "IN_FILE_DUPLICATE", "message": f"Duplicate medium_code '{code}' in file."})
                continue
            seen_keys.add(key)
            if code in existing:
                duplicate_rows.append({"row_number": idx, "key": code})
                continue
            valid_rows.append({"row_number": idx, "medium_code": code, "name": name, "description": r.get("description") or None, "is_default": is_def})

    elif entity_type == "ACADEMIC_DEPARTMENT":
        existing = {
            d.department_code.upper()
            for d in session.scalars(
                select(AcademicDepartment).where(
                    AcademicDepartment.organization_id == organization_id,
                    AcademicDepartment.school_id == school_id,
                )
            ).all()
        }
        for idx, r in enumerate(rows, start=2):
            name = r["name"]
            desc = r.get("description") or None
            if not r["department_code"] or not name:
                errors.append({"row_number": idx, "field": "department_code/name", "error_code": "REQUIRED", "message": "department_code and name are required."})
                continue
            if len(name) > 160 or (desc is not None and len(desc) > 500):
                errors.append({"row_number": idx, "field": "name/description", "error_code": "LENGTH", "message": "Department name/description exceeds field length."})
                continue
            # F-28: the ordinary endpoint's code rule, so preview and execution agree.
            try:
                code = code_value(r["department_code"], "department_code", 40)
            except InvalidInput as exc:
                errors.append({"row_number": idx, "field": "department_code", "error_code": "INVALID_VALUE", "message": str(exc)})
                continue
            key = (code.upper(),)
            if key in seen_keys:
                errors.append({"row_number": idx, "field": "department_code", "error_code": "IN_FILE_DUPLICATE", "message": f"Duplicate department_code '{code}' in file."})
                continue
            seen_keys.add(key)
            if code.upper() in existing:
                duplicate_rows.append({"row_number": idx, "key": code.upper()})
                continue
            valid_rows.append({"row_number": idx, "department_code": code, "name": name, "description": desc})

    elif entity_type == "ACADEMIC_SUBJECT":
        existing = {
            s.subject_code.upper()
            for s in session.scalars(
                select(AcademicSubject).where(
                    AcademicSubject.organization_id == organization_id,
                    AcademicSubject.school_id == school_id,
                )
            ).all()
        }
        depts = {
            d.department_code.upper(): d.id
            for d in session.scalars(
                select(AcademicDepartment).where(
                    AcademicDepartment.organization_id == organization_id,
                    AcademicDepartment.school_id == school_id,
                    AcademicDepartment.status == ACTIVE,
                )
            ).all()
        }
        for idx, r in enumerate(rows, start=2):
            code = r["subject_code"].upper()
            name = r["name"]
            cat = (r.get("category") or "CORE").upper()
            dept_code = (r.get("department_code") or "").upper()
            if not code or not name:
                errors.append({"row_number": idx, "field": "subject_code/name", "error_code": "REQUIRED", "message": "subject_code and name are required."})
                continue
            if cat not in SUBJECT_CATEGORIES:
                errors.append({"row_number": idx, "field": "category", "error_code": "INVALID_ENUM", "message": f"Invalid category '{cat}'."})
                continue
            dept_id = None
            if dept_code:
                dept_id = depts.get(dept_code)
                if dept_id is None:
                    errors.append({"row_number": idx, "field": "department_code", "error_code": "MISSING_REF", "message": f"Active department '{dept_code}' not found."})
                    continue
            key = (code,)
            if key in seen_keys:
                errors.append({"row_number": idx, "field": "subject_code", "error_code": "IN_FILE_DUPLICATE", "message": f"Duplicate subject_code '{code}' in file."})
                continue
            seen_keys.add(key)
            if code in existing:
                duplicate_rows.append({"row_number": idx, "key": code})
                continue
            valid_rows.append({"row_number": idx, "subject_code": code, "name": name, "category": cat, "description": r.get("description") or None, "department_id": dept_id})

    elif entity_type in ("CAMPUS_BUILDING", "CAMPUS_FLOOR", "CAMPUS_FACILITY"):
        campuses = _school_campuses_by_code(session, organization_id, school_id)
        for idx, r in enumerate(rows, start=2):
            c_code = r["campus_code"].upper()
            camp = campuses.get(c_code)
            if camp is None:
                errors.append({"row_number": idx, "field": "campus_code", "error_code": "MISSING_REF", "message": f"Assigned campus '{c_code}' not found."})
                continue
            if entity_type == "CAMPUS_BUILDING":
                b_code = r["building_code"].upper()
                name = r["name"]
                if not b_code or not name:
                    errors.append({"row_number": idx, "field": "building_code/name", "error_code": "REQUIRED", "message": "building_code and name are required."})
                    continue
                key = (c_code, b_code)
                if key in seen_keys:
                    errors.append({"row_number": idx, "field": "building_code", "error_code": "IN_FILE_DUPLICATE", "message": f"Duplicate building_code '{b_code}' for campus '{c_code}'."})
                    continue
                seen_keys.add(key)
                dup = session.scalar(
                    select(CampusBuilding.id).where(
                        CampusBuilding.organization_id == organization_id,
                        CampusBuilding.campus_id == camp.id,
                        CampusBuilding.building_code == b_code,
                    )
                )
                if dup is not None:
                    duplicate_rows.append({"row_number": idx, "key": f"{c_code}/{b_code}"})
                    continue
                valid_rows.append({"row_number": idx, "campus_id": camp.id, "building_code": b_code, "name": name, "description": r.get("description") or None})

            elif entity_type == "CAMPUS_FLOOR":
                b_code = r["building_code"].upper()
                f_code = r["floor_code"].upper()
                label = r["label"]
                bld = session.scalar(
                    select(CampusBuilding).where(
                        CampusBuilding.organization_id == organization_id,
                        CampusBuilding.campus_id == camp.id,
                        CampusBuilding.building_code == b_code,
                        CampusBuilding.status == ACTIVE,
                    )
                )
                if bld is None:
                    errors.append({"row_number": idx, "field": "building_code", "error_code": "MISSING_REF", "message": f"Active building '{b_code}' not found on campus '{c_code}'."})
                    continue
                try:
                    order_val = int(r["display_order"]) if r.get("display_order") else 0
                except ValueError:
                    errors.append({"row_number": idx, "field": "display_order", "error_code": "INVALID_INT", "message": "display_order must be an integer."})
                    continue
                key = (c_code, b_code, f_code)
                if key in seen_keys:
                    errors.append({"row_number": idx, "field": "floor_code", "error_code": "IN_FILE_DUPLICATE", "message": f"Duplicate floor_code '{f_code}'."})
                    continue
                seen_keys.add(key)
                dup = session.scalar(
                    select(CampusFloor.id).where(
                        CampusFloor.organization_id == organization_id,
                        CampusFloor.campus_id == camp.id,
                        CampusFloor.building_id == bld.id,
                        CampusFloor.floor_code == f_code,
                    )
                )
                if dup is not None:
                    duplicate_rows.append({"row_number": idx, "key": f"{c_code}/{b_code}/{f_code}"})
                    continue
                valid_rows.append({"row_number": idx, "campus_id": camp.id, "building_id": bld.id, "floor_code": f_code, "label": label, "display_order": order_val})

            else:  # CAMPUS_FACILITY
                fac_code = r["facility_code"].upper()
                name = r["name"]
                f_type = r["facility_type"].upper()
                if not fac_code or not name or not f_type:
                    errors.append({"row_number": idx, "field": "facility_code/name/facility_type", "error_code": "REQUIRED", "message": "facility_code, name, and facility_type are required."})
                    continue
                b_code = (r.get("building_code") or "").upper()
                fl_code = (r.get("floor_code") or "").upper()
                bld_id = None
                flr_id = None
                if fl_code and not b_code:
                    errors.append({"row_number": idx, "field": "building_code", "error_code": "MISSING_PARENT", "message": "floor_code requires building_code."})
                    continue
                if b_code:
                    bld = session.scalar(
                        select(CampusBuilding).where(
                            CampusBuilding.organization_id == organization_id,
                            CampusBuilding.campus_id == camp.id,
                            CampusBuilding.building_code == b_code,
                            CampusBuilding.status == ACTIVE,
                        )
                    )
                    if bld is None:
                        errors.append({"row_number": idx, "field": "building_code", "error_code": "MISSING_REF", "message": f"Active building '{b_code}' not found."})
                        continue
                    bld_id = bld.id
                    if fl_code:
                        flr = session.scalar(
                            select(CampusFloor).where(
                                CampusFloor.organization_id == organization_id,
                                CampusFloor.campus_id == camp.id,
                                CampusFloor.building_id == bld.id,
                                CampusFloor.floor_code == fl_code,
                                CampusFloor.status == ACTIVE,
                            )
                        )
                        if flr is None:
                            errors.append({"row_number": idx, "field": "floor_code", "error_code": "MISSING_REF", "message": f"Active floor '{fl_code}' not found."})
                            continue
                        flr_id = flr.id
                cap_val = None
                if r.get("physical_capacity"):
                    try:
                        cap_val = int(r["physical_capacity"])
                        if cap_val <= 0:
                            raise ValueError()
                    except ValueError:
                        errors.append({"row_number": idx, "field": "physical_capacity", "error_code": "INVALID_INT", "message": "physical_capacity must be a positive integer."})
                        continue
                key = (c_code, fac_code)
                if key in seen_keys:
                    errors.append({"row_number": idx, "field": "facility_code", "error_code": "IN_FILE_DUPLICATE", "message": f"Duplicate facility_code '{fac_code}'."})
                    continue
                seen_keys.add(key)
                dup = session.scalar(
                    select(CampusFacility.id).where(
                        CampusFacility.organization_id == organization_id,
                        CampusFacility.campus_id == camp.id,
                        CampusFacility.facility_code == fac_code,
                    )
                )
                if dup is not None:
                    duplicate_rows.append({"row_number": idx, "key": f"{c_code}/{fac_code}"})
                    continue
                valid_rows.append(
                    {
                        "row_number": idx,
                        "campus_id": camp.id,
                        "building_id": bld_id,
                        "floor_id": flr_id,
                        "facility_code": fac_code,
                        "name": name,
                        "facility_type": f_type,
                        "description": r.get("description") or None,
                        "physical_capacity": cap_val,
                    }
                )

    return {
        "total_rows": len(rows),
        "valid_rows": valid_rows,
        "duplicate_rows": duplicate_rows,
        "errors": errors,
    }


def preview_bulk_import(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    *,
    entity_type: str,
    template_version: str,
    duplicate_mode: str,
    csv_bytes: bytes,
) -> dict[str, Any]:
    _enforce_school_ctx(ctx, school_id)
    key = entity_type.strip().upper()
    if key not in TEMPLATES:
        raise InvalidInput("Unsupported entity_type.")
    dup_mode = duplicate_mode.strip().upper()
    if dup_mode not in DUPLICATE_MODES:
        raise InvalidInput("duplicate_mode must be FAIL_ON_DUPLICATE or SKIP_EXISTING.")

    _access = resolve(session, ctx)
    _access.require(TEMPLATES[key]["required_permission"], school_id)
    _require_bulk_unconfined(_access, key, TEMPLATES[key]["required_permission"], school_id)
    _require_school(session, organization_id, school_id, require_active=False)

    digest, rows = _parse_csv_bytes(csv_bytes, key, template_version)
    plan = _validate_and_plan_rows(session, organization_id, school_id, key, rows)
    if key in ("CAMPUS_BUILDING", "CAMPUS_FLOOR", "CAMPUS_FACILITY"):
        for cid in {item["campus_id"] for item in plan["valid_rows"]}:
            fac_svc._require_campus_manage(session, ctx, organization_id, cid)
    has_blocking_dups = dup_mode == "FAIL_ON_DUPLICATE" and len(plan["duplicate_rows"]) > 0
    return {
        "entity_type": key,
        "template_version": template_version,
        "duplicate_mode": dup_mode,
        "file_sha256": digest,
        "total_rows": plan["total_rows"],
        "valid_count": len(plan["valid_rows"]),
        "duplicate_count": len(plan["duplicate_rows"]),
        "error_count": len(plan["errors"]),
        "can_execute": len(plan["errors"]) == 0 and not has_blocking_dups,
        "errors": plan["errors"],
        "duplicates": plan["duplicate_rows"],
    }


def execute_bulk_import(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    *,
    idempotency_key: str,
    entity_type: str,
    template_version: str,
    duplicate_mode: str,
    csv_bytes: bytes,
) -> BulkImportBatch:
    _enforce_school_ctx(ctx, school_id)
    key = entity_type.strip().upper()
    if key not in TEMPLATES:
        raise InvalidInput("Unsupported entity_type.")
    dup_mode = duplicate_mode.strip().upper()
    if dup_mode not in DUPLICATE_MODES:
        raise InvalidInput("duplicate_mode must be FAIL_ON_DUPLICATE or SKIP_EXISTING.")

    clean_idemp = idempotency_key.strip()
    if not clean_idemp or len(clean_idemp) > 64:
        raise InvalidInput("idempotency_key must be 1-64 characters.")

    lock_organization(session, organization_id, exclusive=False)  # F-49
    _access = resolve(session, ctx)
    _access.require(TEMPLATES[key]["required_permission"], school_id)
    _require_bulk_unconfined(_access, key, TEMPLATES[key]["required_permission"], school_id)
    _require_school(session, organization_id, school_id, require_active=True)

    digest = hashlib.sha256(csv_bytes).hexdigest()
    existing_batch = session.scalar(
        select(BulkImportBatch).where(
            BulkImportBatch.organization_id == organization_id,
            BulkImportBatch.school_id == school_id,
            BulkImportBatch.idempotency_key == clean_idemp,
        )
    )
    if existing_batch is not None:
        if (
            existing_batch.entity_type != key
            or existing_batch.template_version != template_version.strip()
            or existing_batch.duplicate_mode != dup_mode
            or existing_batch.file_sha256 != digest
        ):
            raise Conflict("Idempotency key already used with different import parameters or file content.")
        return existing_batch

    digest, rows = _parse_csv_bytes(csv_bytes, key, template_version)
    plan = _validate_and_plan_rows(session, organization_id, school_id, key, rows)
    if plan["errors"]:
        raise InvalidInput(f"Import validation failed with {len(plan['errors'])} row error(s).")
    if dup_mode == "FAIL_ON_DUPLICATE" and plan["duplicate_rows"]:
        raise Conflict(f"Import aborted: {len(plan['duplicate_rows'])} duplicate record(s) already exist.")

    created = 0
    for item in plan["valid_rows"]:
        if key == "TEACHING_MEDIUM":
            ext_svc.create_teaching_medium(
                session,
                ctx,
                organization_id,
                school_id,
                medium_code=item["medium_code"],
                name=item["name"],
                description=item["description"],
                is_default=item["is_default"],
            )
        elif key == "ACADEMIC_DEPARTMENT":
            # F-28: the same creation core as the ordinary endpoint (code_value
            # normalization, field limits, School lock, duplicate refusal, audit),
            # joined to this import's single transaction.
            acad_svc.create_department_for_user(
                session,
                ctx.actor_user_id,
                organization_id,
                school_id,
                department_code=item["department_code"],
                name=item["name"],
                description=item["description"],
                in_transaction_ctx=ctx,
            )
        elif key in HIERARCHY_ENTITIES:
            _execute_hierarchy_row(session, ctx, organization_id, school_id, key, item)
        elif key == "ACADEMIC_SUBJECT":
            ext_svc.create_subject(
                session,
                ctx,
                organization_id,
                school_id,
                subject_code=item["subject_code"],
                name=item["name"],
                category=item["category"],
                description=item["description"],
                department_id=item["department_id"],
            )
        elif key == "CAMPUS_BUILDING":
            fac_svc.create_building(
                session,
                ctx,
                organization_id,
                item["campus_id"],
                building_code=item["building_code"],
                name=item["name"],
                description=item["description"],
            )
        elif key == "CAMPUS_FLOOR":
            fac_svc.create_floor(
                session,
                ctx,
                organization_id,
                item["campus_id"],
                item["building_id"],
                floor_code=item["floor_code"],
                label=item["label"],
                display_order=item["display_order"],
            )
        elif key == "CAMPUS_FACILITY":
            fac_svc.create_facility(
                session,
                ctx,
                organization_id,
                item["campus_id"],
                facility_code=item["facility_code"],
                name=item["name"],
                facility_type=item["facility_type"],
                building_id=item["building_id"],
                floor_id=item["floor_id"],
                description=item["description"],
                physical_capacity=item["physical_capacity"],
            )
        created += 1

    skipped = len(plan["duplicate_rows"])
    batch = BulkImportBatch(
        organization_id=organization_id,
        school_id=school_id,
        idempotency_key=clean_idemp,
        entity_type=key,
        template_version=template_version.strip(),
        duplicate_mode=dup_mode,
        file_sha256=digest,
        total_rows=plan["total_rows"],
        created_count=created,
        updated_count=0,
        skipped_count=skipped,
        failed_count=0,
        result_summary_json={"duplicates": plan["duplicate_rows"]},
        status="COMPLETED",
        executed_by_user_id=ctx.actor_user_id,
        executed_at=datetime.now(timezone.utc),
    )
    session.add(batch)
    session.flush()
    tenant_event(
        session,
        ctx,
        "bulk_import_batch.executed",
        batch,
        changes={"entity_type": key, "created_count": created, "skipped_count": skipped},
    )
    return batch


def get_import_batch(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    batch_id: int,
) -> BulkImportBatch:
    _enforce_school_ctx(ctx, school_id)
    access = resolve(session, ctx)
    if not (access.allows("academic.view", school_id) or access.allows("campus.view", school_id)):
        access.require("academic.view", school_id)
    batch = session.scalar(
        select(BulkImportBatch).where(
            BulkImportBatch.organization_id == organization_id,
            BulkImportBatch.school_id == school_id,
            BulkImportBatch.id == batch_id,
        )
    )
    if batch is None:
        raise NotFound("Bulk import batch not found.")
    spec = TEMPLATES.get(batch.entity_type)
    if spec is not None:
        access.require(spec["export_permission"], school_id)
        _require_bulk_unconfined(access, spec["entity_type"], spec["export_permission"], school_id)
    return batch


def export_master_data_csv(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    *,
    entity_type: str,
) -> str:
    """Authorized, formula-injection-safe CSV export of School Foundation master data."""
    _enforce_school_ctx(ctx, school_id)
    key = entity_type.strip().upper()
    if key not in TEMPLATES:
        raise InvalidInput("Unsupported entity_type.")
    spec = TEMPLATES[key]
    _access = resolve(session, ctx)
    _access.require(spec["export_permission"], school_id)
    _require_bulk_unconfined(_access, key, spec["export_permission"], school_id)
    _require_school(session, organization_id, school_id, require_active=False)

    cols = spec["required_columns"] + spec["optional_columns"]
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=cols, lineterminator="\n")
    writer.writeheader()

    if key == "TEACHING_MEDIUM":
        for m in session.scalars(
            select(TeachingMedium).where(TeachingMedium.organization_id == organization_id, TeachingMedium.school_id == school_id).order_by(TeachingMedium.id)
        ).all():
            writer.writerow({"medium_code": _csv_safe(m.medium_code), "name": _csv_safe(m.name), "description": _csv_safe(m.description), "is_default": str(bool(m.is_default)).lower()})
    elif key == "ACADEMIC_DEPARTMENT":
        for d in session.scalars(
            select(AcademicDepartment).where(AcademicDepartment.organization_id == organization_id, AcademicDepartment.school_id == school_id).order_by(AcademicDepartment.id)
        ).all():
            writer.writerow({"department_code": _csv_safe(d.department_code), "name": _csv_safe(d.name), "description": _csv_safe(d.description)})
    elif key == "ACADEMIC_SUBJECT":
        depts = {d.id: d.department_code for d in session.scalars(select(AcademicDepartment).where(AcademicDepartment.organization_id == organization_id, AcademicDepartment.school_id == school_id)).all()}
        for s in session.scalars(
            select(AcademicSubject).where(AcademicSubject.organization_id == organization_id, AcademicSubject.school_id == school_id).order_by(AcademicSubject.id)
        ).all():
            writer.writerow({"subject_code": _csv_safe(s.subject_code), "name": _csv_safe(s.name), "category": _csv_safe(s.category), "description": _csv_safe(s.description), "department_code": _csv_safe(depts.get(s.department_id or 0, ""))})
    elif key in HIERARCHY_ENTITIES:
        _export_hierarchy(session, writer, organization_id, school_id, key)
    else:
        campuses = _school_campuses_by_code(session, organization_id, school_id)
        c_by_id = {c.id: code for code, c in campuses.items()}
        if c_by_id:
            if key == "CAMPUS_BUILDING":
                for b in session.scalars(
                    select(CampusBuilding).where(CampusBuilding.organization_id == organization_id, CampusBuilding.campus_id.in_(c_by_id)).order_by(CampusBuilding.id)
                ).all():
                    writer.writerow({"campus_code": _csv_safe(c_by_id[b.campus_id]), "building_code": _csv_safe(b.building_code), "name": _csv_safe(b.name), "description": _csv_safe(b.description)})
            elif key == "CAMPUS_FLOOR":
                blds = {b.id: b for b in session.scalars(select(CampusBuilding).where(CampusBuilding.organization_id == organization_id, CampusBuilding.campus_id.in_(c_by_id))).all()}
                for fl in session.scalars(
                    select(CampusFloor).where(CampusFloor.organization_id == organization_id, CampusFloor.campus_id.in_(c_by_id)).order_by(CampusFloor.id)
                ).all():
                    b = blds.get(fl.building_id)
                    writer.writerow({"campus_code": _csv_safe(c_by_id[fl.campus_id]), "building_code": _csv_safe(b.building_code if b else ""), "floor_code": _csv_safe(fl.floor_code), "label": _csv_safe(fl.label), "display_order": str(fl.display_order)})
            elif key == "CAMPUS_FACILITY":
                blds = {b.id: b.building_code for b in session.scalars(select(CampusBuilding).where(CampusBuilding.organization_id == organization_id, CampusBuilding.campus_id.in_(c_by_id))).all()}
                flrs = {f.id: f.floor_code for f in session.scalars(select(CampusFloor).where(CampusFloor.organization_id == organization_id, CampusFloor.campus_id.in_(c_by_id))).all()}
                for fa in session.scalars(
                    select(CampusFacility).where(CampusFacility.organization_id == organization_id, CampusFacility.campus_id.in_(c_by_id)).order_by(CampusFacility.id)
                ).all():
                    writer.writerow({
                        "campus_code": _csv_safe(c_by_id[fa.campus_id]),
                        "facility_code": _csv_safe(fa.facility_code),
                        "name": _csv_safe(fa.name),
                        "facility_type": _csv_safe(fa.facility_type),
                        "building_code": _csv_safe(blds.get(fa.building_id or 0, "")),
                        "floor_code": _csv_safe(flrs.get(fa.floor_id or 0, "")),
                        "description": _csv_safe(fa.description),
                        "physical_capacity": "" if fa.physical_capacity is None else str(fa.physical_capacity),
                    })
    return buf.getvalue()


def _export_hierarchy(session: Session, writer: csv.DictWriter, organization_id: int, school_id: int, key: str) -> None:
    def scoped(model: Any):
        return select(model).where(model.organization_id == organization_id, model.school_id == school_id)

    cfgs = {c.id: c.config_code for c in session.scalars(scoped(SchoolAcademicConfig)).all()}
    levels = {lv.id: lv.level_code for lv in session.scalars(scoped(AcademicLevel)).all()}
    depts = {d.id: d.department_code for d in session.scalars(scoped(AcademicDepartment)).all()}
    classes = {c.id: c.class_code for c in session.scalars(scoped(AcademicClass)).all()}
    streams = {st.id: st.stream_code for st in session.scalars(scoped(AcademicStream)).all()}

    def d(v: date | None) -> str:
        return "" if v is None else v.isoformat()

    if key == "ACADEMIC_LEVEL":
        for lv in session.scalars(scoped(AcademicLevel).order_by(AcademicLevel.id)).all():
            writer.writerow({"config_code": _csv_safe(cfgs.get(lv.config_id, "")), "level_code": _csv_safe(lv.level_code), "name": _csv_safe(lv.name), "parent_level_code": _csv_safe(levels.get(lv.parent_level_id or 0, "")), "display_order": str(lv.display_order), "effective_from": d(lv.effective_from), "effective_to": d(lv.effective_to)})
    elif key == "ACADEMIC_STREAM":
        for st in session.scalars(scoped(AcademicStream).order_by(AcademicStream.id)).all():
            writer.writerow({"config_code": _csv_safe(cfgs.get(st.config_id, "")), "stream_code": _csv_safe(st.stream_code), "name": _csv_safe(st.name), "department_code": _csv_safe(depts.get(st.department_id or 0, "")), "display_order": str(st.display_order)})
    elif key == "ACADEMIC_CLASS":
        for c in session.scalars(scoped(AcademicClass).order_by(AcademicClass.id)).all():
            writer.writerow({"config_code": _csv_safe(cfgs.get(c.config_id, "")), "class_code": _csv_safe(c.class_code), "name": _csv_safe(c.name), "level_code": _csv_safe(levels.get(c.level_id or 0, "")), "department_code": _csv_safe(depts.get(c.department_id or 0, "")), "display_order": str(c.display_order), "allows_streams": str(bool(c.allows_streams)).lower(), "effective_from": d(c.effective_from), "effective_to": d(c.effective_to)})
    else:
        for sec in session.scalars(scoped(AcademicSection).order_by(AcademicSection.id)).all():
            writer.writerow({"config_code": _csv_safe(cfgs.get(sec.config_id, "")), "class_code": _csv_safe(classes.get(sec.class_id, "")), "section_code": _csv_safe(sec.section_code), "name": _csv_safe(sec.name), "stream_code": _csv_safe(streams.get(sec.stream_id or 0, "")), "display_order": str(sec.display_order), "capacity": "" if sec.capacity is None else str(sec.capacity), "effective_from": d(sec.effective_from), "effective_to": d(sec.effective_to)})
