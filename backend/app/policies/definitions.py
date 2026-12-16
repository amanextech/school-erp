"""System-seeded typed policy definitions and typed School setting specifications.

Starter legal-capable definitions are NOT activated as mandatory legal rules;
any mandatory legal policy requires explicit legal-domain validation by the Product Owner.
"""

from __future__ import annotations

from typing import Any

from app.errors import InvalidInput

STARTER_POLICY_DEFINITIONS: tuple[dict[str, Any], ...] = (
    {
        "policy_code": "academic.allow_overlapping_planning_years",
        "name": "Allow Overlapping Planning Academic Years",
        "category": "ACADEMIC",
        "value_type": "BOOLEAN",
        "allowed_scopes": "TRUST_AND_SCHOOL",
        "default_overridable": True,
        "is_system_mandatory": False,
        "default_value_json": {"value": True},
        "validation_spec_json": {},
        "description": "Controls whether draft/planning academic years may overlap in date range.",
    },
    {
        "policy_code": "academic.require_stream_for_senior_secondary",
        "name": "Require Stream for Senior Secondary Sections",
        "category": "ACADEMIC",
        "value_type": "BOOLEAN",
        "allowed_scopes": "TRUST_AND_SCHOOL",
        "default_overridable": True,
        "is_system_mandatory": False,
        "default_value_json": {"value": False},
        "validation_spec_json": {},
        "description": "Advisory/configurable rule for whether senior-secondary sections require a stream.",
    },
    {
        "policy_code": "calendar.default_week_start_day",
        "name": "Default Academic Week Start Day",
        "category": "CALENDAR",
        "value_type": "ENUM",
        "allowed_scopes": "TRUST_AND_SCHOOL",
        "default_overridable": True,
        "is_system_mandatory": False,
        "default_value_json": {"value": "MONDAY"},
        "validation_spec_json": {"allowed_values": ["MONDAY", "SUNDAY", "SATURDAY"]},
        "description": "Default first day of the week for School academic calendars.",
    },
    {
        "policy_code": "school.attendance_cutoff_grace_minutes",
        "name": "Attendance Cutoff Grace Minutes",
        "category": "OPERATIONS",
        "value_type": "INTEGER",
        "allowed_scopes": "TRUST_AND_SCHOOL",
        "default_overridable": True,
        "is_system_mandatory": False,
        "default_value_json": {"value": 15},
        "validation_spec_json": {"min": 0, "max": 180},
        "description": "Configurable grace window in minutes for future attendance workflows.",
    },
    {
        "policy_code": "legal.student_record_retention_years",
        "name": "Student Record Retention Period (Years)",
        "category": "LEGAL",
        "value_type": "INTEGER",
        "allowed_scopes": "TRUST_AND_SCHOOL",
        "default_overridable": True,
        "is_system_mandatory": False,
        "default_value_json": {"value": 10},
        "validation_spec_json": {"min": 1, "max": 99},
        "description": "Configurable retention period metadata; requires legal-domain validation before mandatory activation.",
    },
    {
        "policy_code": "security.audit_trail_required",
        "name": "Mandatory Institutional Audit Trail",
        "category": "OPERATIONS",
        "value_type": "BOOLEAN",
        "allowed_scopes": "SYSTEM_ONLY",
        "default_overridable": False,
        "is_system_mandatory": True,
        "default_value_json": {"value": True},
        "validation_spec_json": {},
        "description": "Non-overridable system safeguard ensuring material mutations remain audited.",
    },
)

# Typed School operational settings (never duplicates school.timezone or academic_year).
SETTING_SPECS: dict[str, dict[str, Any]] = {
    "working_days": {
        "value_type": "STRING_LIST",
        "allowed_values": ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"],
        "default": ["MON", "TUE", "WED", "THU", "FRI", "SAT"],
    },
    "default_section_capacity": {
        "value_type": "INTEGER",
        "min": 1,
        "max": 500,
        "default": 40,
    },
    "day_start_time": {
        "value_type": "TIME_HHMM",
        "default": "08:00",
    },
    "day_end_time": {
        "value_type": "TIME_HHMM",
        "default": "14:30",
    },
    "allow_mid_year_section_transfer": {
        "value_type": "BOOLEAN",
        "default": True,
    },
    "default_grading_scale_label": {
        "value_type": "STRING",
        "max_length": 40,
        "default": "PERCENTAGE",
    },
}


def validate_typed_policy_value(
    value_type: str, spec: dict[str, Any] | None, payload: Any
) -> dict[str, Any]:
    """Validate a policy value wrapper ``{"value": ...}`` against its typed definition."""
    if not isinstance(payload, dict) or "value" not in payload or set(payload.keys()) != {"value"}:
        raise InvalidInput("value_json must be an object with a single 'value' key.")
    val = payload["value"]
    rules = spec or {}
    if value_type == "BOOLEAN":
        if type(val) is not bool:
            raise InvalidInput("Policy value must be a boolean.")
    elif value_type == "INTEGER":
        if type(val) is not int:
            raise InvalidInput("Policy value must be an integer.")
        if "min" in rules and val < rules["min"]:
            raise InvalidInput(f"Policy value must be >= {rules['min']}.")
        if "max" in rules and val > rules["max"]:
            raise InvalidInput(f"Policy value must be <= {rules['max']}.")
    elif value_type == "ENUM":
        allowed = rules.get("allowed_values", ())
        if not isinstance(val, str) or val not in allowed:
            raise InvalidInput(f"Policy value must be one of: {', '.join(allowed)}.")
    elif value_type == "STRING":
        if not isinstance(val, str) or not val.strip():
            raise InvalidInput("Policy value must be a non-empty string.")
        max_len = int(rules.get("max_length", 200))
        if len(val.strip()) > max_len:
            raise InvalidInput(f"Policy value exceeds {max_len} characters.")
        return {"value": val.strip()}
    elif value_type == "JSON_SCHEMA":
        if not isinstance(val, dict):
            raise InvalidInput("Policy value must be a JSON object.")
    else:
        raise InvalidInput(f"Unsupported policy value_type: {value_type}.")
    return {"value": val}


def validate_typed_setting_value(setting_key: str, payload: Any) -> dict[str, Any]:
    """Validate a typed School setting value ``{"value": ...}``."""
    spec = SETTING_SPECS.get(setting_key)
    if spec is None:
        raise InvalidInput(f"Unknown setting_key: {setting_key}.")
    if not isinstance(payload, dict) or "value" not in payload or set(payload.keys()) != {"value"}:
        raise InvalidInput("value_json must be an object with a single 'value' key.")
    val = payload["value"]
    vtype = spec["value_type"]
    if vtype == "BOOLEAN":
        if type(val) is not bool:
            raise InvalidInput("Setting value must be a boolean.")
    elif vtype == "INTEGER":
        if type(val) is not int or val < spec["min"] or val > spec["max"]:
            raise InvalidInput(f"Setting value must be an integer between {spec['min']} and {spec['max']}.")
    elif vtype == "STRING":
        if not isinstance(val, str) or not val.strip() or len(val.strip()) > spec["max_length"]:
            raise InvalidInput("Invalid string setting value.")
        return {"value": val.strip()}
    elif vtype == "STRING_LIST":
        if not isinstance(val, list) or not val or any(not isinstance(x, str) or x not in spec["allowed_values"] for x in val):
            raise InvalidInput(f"Setting value must be a non-empty list from: {', '.join(spec['allowed_values'])}.")
    elif vtype == "TIME_HHMM":
        if not isinstance(val, str) or len(val) != 5 or val[2] != ":":
            raise InvalidInput("Time setting must be HH:MM (24-hour).")
        hh, mm = val[:2], val[3:]
        if not (hh.isdigit() and mm.isdigit() and 0 <= int(hh) <= 23 and 0 <= int(mm) <= 59):
            raise InvalidInput("Time setting must be a valid HH:MM.")
    return {"value": val}
