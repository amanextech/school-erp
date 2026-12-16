"""Unit and structural tests for SCHOOL-FOUNDATION-010 (SCH-032, SCH-034, SCH-033)."""

from __future__ import annotations

import pytest

from app.academics.rollover_models import AcademicRolloverRun
from app.academics.rollover_service import _validate_categories
from app.bulk_data.models import BulkImportBatch
from app.bulk_data.service import _csv_safe, _parse_csv_bytes, list_supported_entities
from app.errors import InvalidInput


def test_010_rollover_category_dependencies() -> None:
    with pytest.raises(InvalidInput):
        _validate_categories(["CURRICULUM_OFFERINGS"])
    with pytest.raises(InvalidInput):
        _validate_categories(["CONFIG_HIERARCHY", "SUBJECT_GROUPS"])
    cats = _validate_categories(["CONFIG_HIERARCHY", "CURRICULUM_OFFERINGS", "SUBJECT_GROUPS", "CAPACITY_PLANS"])
    assert "CAPACITY_PLANS" in cats


def test_010_bulk_csv_safety_and_formula_neutralization() -> None:
    assert _csv_safe("=CMD|' /C calc'!A0") == "'=CMD|' /C calc'!A0"
    assert _csv_safe("+1+1") == "'+1+1"
    assert _csv_safe("-1") == "'-1"
    assert _csv_safe("@SUM(A1)") == "'@SUM(A1)"
    assert _csv_safe("Normal Text") == "Normal Text"

    # Protected ownership column rejected
    with pytest.raises(InvalidInput, match="Protected ownership"):
        _parse_csv_bytes(b"organization_id,medium_code,name\n1,EN,English\n", "TEACHING_MEDIUM", "1.0")

    # Binary NUL bytes rejected
    with pytest.raises(InvalidInput, match="Binary"):
        _parse_csv_bytes(b"medium_code,name\n\x00EN,English\n", "TEACHING_MEDIUM", "1.0")

    inv = list_supported_entities()
    assert len(inv["supported"]) == 10
    assert "USER_ACCOUNT" in inv["unsupported"]
    assert AcademicRolloverRun.__tablename__ == "academic_rollover_run"
    assert BulkImportBatch.__tablename__ == "bulk_import_batch"
