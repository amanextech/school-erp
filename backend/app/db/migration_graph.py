"""Read-only analysis of the Alembic revision graph (PAR-003).

Two development workstreams work from the common baseline ``0035`` and each owns an
identifier range:

* Acer (School Foundation and shared work): ``0036`` .. ``0899``, ascending.
* ASUS (Student Foundation): ``0999`` .. ``0900``, descending.

Until the workstreams are integrated the two histories may be separate Alembic heads.
That is expected and is not corruption; a head that descends from neither workstream
is. Execution order is always decided by ``down_revision`` links. The identifier
ranges are only an ownership convention, used here to tell the workstreams apart and
to refuse a revision that depends on another workstream's history before integration.
History joined by a merge revision is shared: later revisions of either workstream may build on it.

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

MIGRATIONS = Path(__file__).resolve().parents[2] / "migrations"

_NUMBERED = re.compile(r"^\d{4}$")
_ACER = range(36, 900)
_ASUS = range(900, 1000)


class Workstream(StrEnum):
    BASELINE = "baseline"
    ACER = "acer"
    ASUS = "asus"
    UNCLASSIFIED = "unclassified"


class HeadState(StrEnum):
    SINGLE = "single"  # one head: the normal state of a branch, and after integration
    PARALLEL = "parallel"  # exactly one head per workstream, both descending from 0035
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
    """Which workstream owns ``revision`` (by its identifier, never by its order)."""
    if revision in _baseline_lineage(script):
        return Workstream.BASELINE
    return workstream_by_identifier(revision)


def workstream_by_identifier(revision: str) -> Workstream:
    """The ownership convention alone, for a revision that is not in the graph."""
    if _NUMBERED.match(revision):
        number = int(revision)
        if number in _ACER:
            return Workstream.ACER
        if number in _ASUS:
            return Workstream.ASUS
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
