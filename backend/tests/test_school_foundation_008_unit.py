"""Unit tests for SCHOOL-FOUNDATION-008 (mediums, subjects, working patterns, shifts)."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest

from app.academics.extended_service import (
    _evaluate_pattern_for_date,
    _validate_hhmm,
    _validate_pattern_rules,
)
from app.audit.events import TENANT_SUBJECTS
from app.authz.permissions import CATALOGUE, DEFAULT_PRINCIPAL_PERMISSIONS
from app.errors import InvalidInput
from tests.approved_permissions import APPROVED_PERMISSIONS


def test_permissions_unchanged_and_audit_subjects_registered() -> None:
    assert set(CATALOGUE) == APPROVED_PERMISSIONS
    assert "academic.view" in DEFAULT_PRINCIPAL_PERMISSIONS
    assert "academic.manage" in DEFAULT_PRINCIPAL_PERMISSIONS
    assert "academic_calendar.manage" in DEFAULT_PRINCIPAL_PERMISSIONS
    for s in (
        "teaching_medium",
        "academic_medium_assignment",
        "academic_subject",
        "curriculum_offering",
        "subject_group",
        "subject_group_item",
        "school_working_pattern",
        "school_shift",
    ):
        assert s in TENANT_SUBJECTS


def test_validate_hhmm_and_pattern_rules() -> None:
    assert _validate_hhmm("08:00", "start") == "08:00"
    assert _validate_hhmm("23:59", "end") == "23:59"
    for bad in ("8:00", "24:00", "12:60", "ab:cd"):
        with pytest.raises(InvalidInput):
            _validate_hhmm(bad, "time")

    days, alt, wom = _validate_pattern_rules("WEEKLY", ["mon", "FRI", "mon"], None, None, None)
    assert days == ["MON", "FRI"]
    assert alt is None and wom is None

    with pytest.raises(InvalidInput):
        _validate_pattern_rules("ALTERNATING_WEEKS", ["MON"], None, ["MON"], None)
    with pytest.raises(InvalidInput):
        _validate_pattern_rules("WEEK_OF_MONTH", ["MON"], None, None, {"SAT": [0]})


def test_evaluate_alternating_and_week_of_month_boundaries() -> None:
    # Alternating weeks anchored on Monday 2026-04-06: Week A=MON-FRI, Week B=MON-SAT
    alt = SimpleNamespace(
        pattern_type="ALTERNATING_WEEKS",
        anchor_date=date(2026, 4, 6),
        weekdays_json=["MON", "TUE", "WED", "THU", "FRI"],
        alternate_weekdays_json=["MON", "TUE", "WED", "THU", "FRI", "SAT"],
        week_of_month_rules_json=None,
    )
    assert _evaluate_pattern_for_date(alt, date(2026, 4, 11)) is False  # Week A Saturday
    assert _evaluate_pattern_for_date(alt, date(2026, 4, 18)) is True   # Week B Saturday

    # 1st & 3rd Saturdays across month/year/leap-year boundaries
    wom = SimpleNamespace(
        pattern_type="WEEK_OF_MONTH",
        anchor_date=None,
        weekdays_json=["MON", "TUE", "WED", "THU", "FRI"],
        alternate_weekdays_json=None,
        week_of_month_rules_json={"SAT": [1, 3]},
    )
    # Feb 2028 (leap year): Feb 5 is 1st Sat, Feb 12 is 2nd Sat, Feb 19 is 3rd Sat, Feb 29 is Tue
    assert _evaluate_pattern_for_date(wom, date(2028, 2, 5)) is True
    assert _evaluate_pattern_for_date(wom, date(2028, 2, 12)) is False
    assert _evaluate_pattern_for_date(wom, date(2028, 2, 19)) is True
    assert _evaluate_pattern_for_date(wom, date(2028, 2, 29)) is True
