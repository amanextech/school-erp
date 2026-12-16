"""Starter board template definitions for CBSE, CISCE, and GSEB.

These are configurable starting points only, never legally authoritative or
certified representations of board regulations.
"""

from __future__ import annotations

from typing import Any

STARTER_DISCLAIMER = (
    "Configurable starter template only; not an officially certified or legally "
    "authoritative board specification. Schools may edit all names and units."
)


def _classes_range(prefix_code: str, start: int, end: int, level_code: str, *, streams: bool = False) -> list[dict[str, Any]]:
    return [
        {
            "class_code": f"{prefix_code}_{n}",
            "name": f"Class {n}",
            "level_code": level_code,
            "display_order": n,
            "allows_streams": streams,
            "sections": [
                {"section_code": "A", "name": "Section A", "display_order": 1},
                {"section_code": "B", "name": "Section B", "display_order": 2},
            ],
        }
        for n in range(start, end + 1)
    ]


CBSE_V1_STRUCTURE: dict[str, Any] = {
    "levels": [
        {"level_code": "FOUNDATIONAL", "name": "Foundational", "display_order": 1},
        {"level_code": "PREPARATORY", "name": "Preparatory", "display_order": 2},
        {"level_code": "MIDDLE", "name": "Middle", "display_order": 3},
        {"level_code": "SECONDARY", "name": "Secondary", "display_order": 4},
        {"level_code": "SENIOR_SECONDARY", "name": "Senior Secondary", "display_order": 5},
    ],
    "departments": [
        {"department_code": "GEN", "name": "General Academics", "display_order": 1},
        {"department_code": "SCI", "name": "Sciences", "display_order": 2},
        {"department_code": "COM", "name": "Commerce", "display_order": 3},
        {"department_code": "HUM", "name": "Humanities", "display_order": 4},
    ],
    "streams": [
        {"stream_code": "SCIENCE", "name": "Science", "department_code": "SCI", "display_order": 1},
        {"stream_code": "COMMERCE", "name": "Commerce", "department_code": "COM", "display_order": 2},
        {"stream_code": "HUMANITIES", "name": "Humanities", "department_code": "HUM", "display_order": 3},
    ],
    "classes": [
        *_classes_range("CLS", 1, 2, "FOUNDATIONAL"),
        *_classes_range("CLS", 3, 5, "PREPARATORY"),
        *_classes_range("CLS", 6, 8, "MIDDLE"),
        *_classes_range("CLS", 9, 10, "SECONDARY"),
        *_classes_range("CLS", 11, 12, "SENIOR_SECONDARY", streams=True),
    ],
}

CISCE_V1_STRUCTURE: dict[str, Any] = {
    "levels": [
        {"level_code": "PRE_PRIMARY", "name": "Pre-Primary", "display_order": 1},
        {"level_code": "PRIMARY", "name": "Primary", "display_order": 2},
        {"level_code": "MIDDLE", "name": "Middle", "display_order": 3},
        {"level_code": "ICSE_SECONDARY", "name": "Secondary (ICSE)", "display_order": 4},
        {"level_code": "ISC_SENIOR", "name": "Senior Secondary (ISC)", "display_order": 5},
    ],
    "departments": [
        {"department_code": "GEN", "name": "General Studies", "display_order": 1},
        {"department_code": "SCI", "name": "Science", "display_order": 2},
        {"department_code": "COM", "name": "Commerce", "display_order": 3},
        {"department_code": "HUM", "name": "Humanities", "display_order": 4},
    ],
    "streams": [
        {"stream_code": "SCIENCE", "name": "Science", "department_code": "SCI", "display_order": 1},
        {"stream_code": "COMMERCE", "name": "Commerce", "department_code": "COM", "display_order": 2},
        {"stream_code": "HUMANITIES", "name": "Humanities", "department_code": "HUM", "display_order": 3},
    ],
    "classes": [
        *_classes_range("STD", 1, 5, "PRIMARY"),
        *_classes_range("STD", 6, 8, "MIDDLE"),
        *_classes_range("STD", 9, 10, "ICSE_SECONDARY"),
        *_classes_range("STD", 11, 12, "ISC_SENIOR", streams=True),
    ],
}

GSEB_V1_STRUCTURE: dict[str, Any] = {
    "levels": [
        {"level_code": "BALVATIKA", "name": "Balvatika / Pre-Primary", "display_order": 1},
        {"level_code": "PRIMARY", "name": "Primary", "display_order": 2},
        {"level_code": "UPPER_PRIMARY", "name": "Upper Primary", "display_order": 3},
        {"level_code": "SECONDARY", "name": "Secondary (SSC)", "display_order": 4},
        {"level_code": "HIGHER_SECONDARY", "name": "Higher Secondary (HSC)", "display_order": 5},
    ],
    "departments": [
        {"department_code": "GEN", "name": "General", "display_order": 1},
        {"department_code": "SCI", "name": "Science", "display_order": 2},
        {"department_code": "GEN_STREAM", "name": "General Stream", "display_order": 3},
    ],
    "streams": [
        {"stream_code": "SCIENCE", "name": "Science", "department_code": "SCI", "display_order": 1},
        {"stream_code": "GENERAL", "name": "General", "department_code": "GEN_STREAM", "display_order": 2},
    ],
    "classes": [
        *_classes_range("STD", 1, 5, "PRIMARY"),
        *_classes_range("STD", 6, 8, "UPPER_PRIMARY"),
        *_classes_range("STD", 9, 10, "SECONDARY"),
        *_classes_range("STD", 11, 12, "HIGHER_SECONDARY", streams=True),
    ],
}

STARTER_BOARDS = (
    ("CBSE", "Central Board of Secondary Education", "CBSE", "CBSE starter board catalogue entry", "CBSE_STARTER", "CBSE Starter Template", CBSE_V1_STRUCTURE),
    ("CISCE", "Council for the Indian School Certificate Examinations", "CISCE", "CISCE starter board catalogue entry", "CISCE_STARTER", "CISCE Starter Template", CISCE_V1_STRUCTURE),
    ("GSEB", "Gujarat Secondary and Higher Secondary Education Board", "GSEB", "GSEB starter board catalogue entry", "GSEB_STARTER", "GSEB Starter Template", GSEB_V1_STRUCTURE),
)
