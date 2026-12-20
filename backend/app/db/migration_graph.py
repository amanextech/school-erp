"""Read-only analysis of the Alembic revision graph (PAR-003, revised by LAPTOP-SWITCH-001).

**Current convention (from 20 December 2026):** development is single-stream on ``main``.
Every new revision, whatever its module, takes the next four-digit number, starting at
``0044``, and its only parent is the number before it (``0044`` follows ``0043``). A
gap, a branch, a merge revision or a new descending identifier is refused.

**Historical revisions** are activated and never edited. From the baseline ``0035``,
two parallel workstreams used ``0036``-``0043`` (ascending) and ``0999``-``0989``
(descending, Student Foundation), joined by the merge revision ``0042``. Those
identifiers keep the rules they were written under.

Execution order is always decided by ``down_revision`` links, never by the number.
Nothing here connects to a database or changes anything.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from alembic.script import Script, ScriptDirectory

BASELINE = "0035"
"""The common baseline both workstreams originate from (Git 397de05, Alembic 0035)."""

HISTORICAL_ASCENDING = range(36, 44)  # 0036..0043
HISTORICAL_DESCENDING = range(989, 1000)  # 0989..0999
FIRST_SEQUENTIAL = 44
"""Every new revision is numbered from here, one after the other."""

MIGRATIONS = Path(__file__).resolve().parents[2] / "migrations"

_NUMBERED = re.compile(r"^\d{4}$")
_SEQUENTIAL = range(FIRST_SEQUENTIAL, 900)  # 0900-0988 stay retired


class Workstream(StrEnum):
    BASELINE = "baseline"
    ACER = "acer"
    ASUS = "asus"
    SEQUENTIAL = "sequential"  # 0044 onwards: the only convention for new revisions
    UNCLASSIFIED = "unclassified"


class HeadState(StrEnum):
    SINGLE = "single"  # one head: the normal state of a branch, and after integration
    PARALLEL = "parallel"  # historical only: one head per former workstream
    INVALID = "invalid"


class MigrationGraphError(RuntimeError):
    """The revision graph is not in a state the caller can use."""


def script_directory(location: Path | str | None = None) -> ScriptDirectory:
    return ScriptDirectory(str(location or MIGRATIONS))


def _baseline_lineage(script: ScriptDirectory) -> set[str]:
    """0035 and everything it depends on (the historical, already activated chain)."""
    try:
        return {r.revision for r in script.walk_revisions(base="base", head=BASELINE)}
    except Exception:  # alembic raises its own error types for an unknown revision
        return set()


def workstream_of(revision: str, script: ScriptDirectory) -> Workstream:
    """Which convention ``revision`` belongs to (by its identifier, never by its order)."""
    if revision in _baseline_lineage(script):
        return Workstream.BASELINE
    return workstream_by_identifier(revision)


def workstream_by_identifier(revision: str) -> Workstream:
    """The identifier convention alone, for a revision that may not be in the graph."""
    if _NUMBERED.match(revision):
        number = int(revision)
        if number in HISTORICAL_ASCENDING:
            return Workstream.ACER
        if number in HISTORICAL_DESCENDING:
            return Workstream.ASUS
        if number in _SEQUENTIAL:
            return Workstream.SEQUENTIAL
    return Workstream.UNCLASSIFIED


def _parents(rev: Script) -> tuple[str, ...]:
    down = rev.down_revision
    if down is None:
        return ()
    return (down,) if isinstance(down, str) else tuple(down)


@dataclass(frozen=True)
class HeadAnalysis:
    state: HeadState
    heads: tuple[str, ...]
    by_workstream: dict[str, str] = field(default_factory=dict)
    problems: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return self.state is not HeadState.INVALID

    def describe(self) -> str:
        detail = "; ".join(self.problems) if self.problems else "no problems"
        return f"{self.state.value}: heads={list(self.heads)} ({detail})"


def analyze_heads(script: ScriptDirectory | None = None) -> HeadAnalysis:
    """Classify the revision graph: single, legitimate parallel, or invalid."""
    script = script or script_directory()
    heads = tuple(sorted(script.get_heads()))
    problems: list[str] = []
    by_workstream: dict[str, str] = {}

    if not heads:
        return HeadAnalysis(HeadState.INVALID, heads, {}, ("no revisions found",))
    try:
        baseline = script.get_revision(BASELINE)
    except Exception:  # alembic raises its own error types here
        baseline = None
    if baseline is None:
        problems.append(f"baseline revision {BASELINE} is missing")
    history = _baseline_lineage(script) if baseline is not None else set()

    # Everything a merge revision joins is shared history that either workstream may build on.
    integrated: set[str] = set()
    for merge in [r for r in script.walk_revisions() if len(_parents(r)) > 1]:
        integrated.update(r.revision for r in script.walk_revisions(base="base", head=merge.revision))

    for rev in script.walk_revisions():
        owner = workstream_of(rev.revision, script)
        if owner is Workstream.UNCLASSIFIED:
            problems.append(f"revision {rev.revision} is outside every workstream range")
            continue
        if owner is Workstream.BASELINE:
            continue
        parents = _parents(rev)
        if owner is Workstream.SEQUENTIAL:
            previous = f"{int(rev.revision) - 1:04d}"
            if parents != (previous,):
                problems.append(
                    f"revision {rev.revision} must follow {previous} alone, "
                    f"not {', '.join(parents) or 'nothing'}"
                )
            continue
        if len(parents) > 1:
            continue  # a merge revision legitimately joins workstreams
        for parent in parents:
            if parent in integrated:
                continue
            parent_owner = workstream_of(parent, script)
            if parent_owner not in (Workstream.BASELINE, owner):
                problems.append(
                    f"revision {rev.revision} ({owner.value}) depends on {parent} "
                    f"({parent_owner.value}): another workstream's history"
                )

    for head in heads:
        if head not in history and baseline is not None:
            ancestors = {r.revision for r in script.walk_revisions(base="base", head=head)}
            if BASELINE not in ancestors:
                problems.append(f"head {head} does not descend from baseline {BASELINE}")
        owner = workstream_of(head, script)
        if owner is Workstream.UNCLASSIFIED:
            continue  # already reported above
        if owner.value in by_workstream:
            problems.append(
                f"two heads in the {owner.value} workstream: "
                f"{by_workstream[owner.value]} and {head}"
            )
        else:
            by_workstream[owner.value] = head

    if problems:
        state = HeadState.INVALID
    elif len(heads) == 1:
        state = HeadState.SINGLE
    else:
        state = HeadState.PARALLEL
    return HeadAnalysis(state, heads, by_workstream, tuple(problems))


def single_head(script: ScriptDirectory | None = None) -> str:
    """The one head of this checkout, or an explicit error naming what is wrong.

    ``alembic upgrade head`` already refuses to run with several heads; this gives the
    same refusal a diagnostic, for tests and tools that must not guess a target.
    """
    analysis = analyze_heads(script)
    if analysis.state is HeadState.SINGLE:
        return analysis.heads[0]
    if analysis.state is HeadState.PARALLEL:
        raise MigrationGraphError(
            f"Ambiguous migration target: parallel workstream heads {list(analysis.heads)}. "
            "Name a revision explicitly, or integrate the histories with a reviewed merge "
            "revision first."
        )
    raise MigrationGraphError(f"Invalid migration graph. {analysis.describe()}")
