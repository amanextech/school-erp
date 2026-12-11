"""LIKE patterns that match user text literally (PRE-COMMIT-HEALTH-001: one implementation).

MariaDB's default LIKE escape character is the backslash, so escaping ``\\``, ``%`` and
``_`` makes a search term match only itself. Use with bounded, validated search text.
"""

from __future__ import annotations


def escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def contains_pattern(text: str) -> str:
    """Matches ``text`` anywhere."""
    return f"%{escape_like(text)}%"


def prefix_pattern(text: str) -> str:
    """Matches values that start with ``text``."""
    return f"{escape_like(text)}%"
