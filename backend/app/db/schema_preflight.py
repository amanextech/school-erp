"""Developer-invoked, read-only check that a database matches this checkout's migrations.

    uv run --env-file <app.env> python -m app.db.schema_preflight [--allow-behind]

It reads ``alembic_version`` with the application account (SELECT only) and compares the
recorded revisions with this checkout's revision graph. It never migrates, repairs or
writes, and it never compares revision numbers: relationships come from the graph.

Outcome (exit code):
  0 CURRENT     the database is at this checkout's head.
  2 BEHIND      the database is on this checkout's history, before its head. Upgrade is
                needed (``--allow-behind`` accepts it, exit 0).
  3 FOREIGN     the database records a revision this checkout does not contain, for
                example because this checkout is older than the database. It is not
                corruption. Do not run this checkout against that database.
  4 UNVERSIONED the database has no recorded revision.
  5 GRAPH       this checkout's own revision graph is invalid or ambiguous.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from enum import StrEnum

from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError

from app.db.config import DatabaseConfigError, app_settings
from app.db.engine import create_database_engine
from app.db.migration_graph import (
    HeadState,
    Workstream,
    analyze_heads,
    script_directory,
    workstream_by_identifier,
)


class Compatibility(StrEnum):
    CURRENT = "CURRENT"
    BEHIND = "BEHIND"
    FOREIGN = "FOREIGN"
    UNVERSIONED = "UNVERSIONED"
    GRAPH = "GRAPH"


EXIT_CODES = {
    Compatibility.CURRENT: 0,
    Compatibility.BEHIND: 2,
    Compatibility.FOREIGN: 3,
    Compatibility.UNVERSIONED: 4,
    Compatibility.GRAPH: 5,
}


@dataclass(frozen=True)
class PreflightResult:
    compatibility: Compatibility
    database_revisions: tuple[str, ...]
    code_heads: tuple[str, ...]
    message: str


def classify(
    database_revisions: list[str] | tuple[str, ...], script: ScriptDirectory | None = None
) -> PreflightResult:
    """Compare recorded revisions with a revision graph. Pure: no database access."""
    script = script or script_directory()
    recorded = tuple(sorted(database_revisions))
    analysis = analyze_heads(script)
    if analysis.state is HeadState.INVALID:
        return PreflightResult(
            Compatibility.GRAPH, recorded, analysis.heads,
            f"This checkout's migration graph is invalid: {analysis.describe()}",
        )
    if analysis.state is HeadState.PARALLEL:
        return PreflightResult(
            Compatibility.GRAPH, recorded, analysis.heads,
            f"This checkout has parallel heads {list(analysis.heads)}; the target is "
            "ambiguous until the histories are integrated.",
        )
    head = analysis.heads[0]
    if not recorded:
        return PreflightResult(
            Compatibility.UNVERSIONED, recorded, analysis.heads,
            "The database has no recorded revision (empty or never migrated).",
        )
    unknown: list[str] = []
    for revision in recorded:
        try:
            known = script.get_revision(revision) is not None
        except Exception:
            known = False
        if not known:
            unknown.append(revision)
    if unknown:
        owners = sorted({_owner_hint(r) for r in unknown})
        return PreflightResult(
            Compatibility.FOREIGN, recorded, analysis.heads,
            f"The database records revision(s) {unknown} that this checkout does not "
            f"contain (looks like: {', '.join(owners)}). This checkout is probably older "
            "than the database; it is not corruption. Update to the latest main before "
            "running it against this database.",
        )
    if recorded == (head,):
        return PreflightResult(Compatibility.CURRENT, recorded, analysis.heads, f"At head {head}.")
    # Every recorded revision is known here; behind means the head is reachable from them.
    reachable = {r.revision for r in script.walk_revisions(base=recorded[0], head=head)} \
        if len(recorded) == 1 else set()
    if len(recorded) == 1 and head in reachable:
        return PreflightResult(
            Compatibility.BEHIND, recorded, analysis.heads,
            f"The database is at {recorded[0]}, behind this checkout's head {head}. "
            "Upgrade through the approved migration procedure.",
        )
    return PreflightResult(
        Compatibility.FOREIGN, recorded, analysis.heads,
        f"The database records {list(recorded)}, which is not a position on the path to "
        f"this checkout's head {head}.",
    )


def _owner_hint(revision: str) -> str:
    """A name for the convention an unknown revision identifier belongs to by convention."""
    # An unknown revision is not in the graph, so only the identifier convention applies.
    owner = workstream_by_identifier(revision)
    return {
        Workstream.ACER: "a historical revision (0036-0043)",
        Workstream.ASUS: "a historical Student revision (0989-0999)",
        Workstream.SEQUENTIAL: "a sequential revision (0044 onwards)",
    }.get(owner, "an unrecognised history")


def read_database_revisions() -> list[str]:
    """SELECT only. Raises on connection problems rather than guessing."""
    engine = create_database_engine(app_settings(), pooled=False)
    try:
        with engine.connect() as connection:
            try:
                return list(connection.scalars(text("SELECT version_num FROM alembic_version")))
            except ProgrammingError:
                return []  # no alembic_version table
    finally:
        engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--allow-behind", action="store_true", help="exit 0 when only an upgrade is pending")
    args = parser.parse_args(argv)
    try:
        revisions = read_database_revisions()
    except DatabaseConfigError as error:
        print(f"PREFLIGHT ERROR: {error}", file=sys.stderr)
        return 1
    except Exception as error:  # connection failure: report the type, never parameters
        print(f"PREFLIGHT ERROR: cannot read the database ({type(error).__name__}).", file=sys.stderr)
        return 1
    result = classify(revisions)
    print(f"{result.compatibility.value}: {result.message}")
    print(f"  database revisions: {list(result.database_revisions)}  code heads: {list(result.code_heads)}")
    if args.allow_behind and result.compatibility is Compatibility.BEHIND:
        return 0
    return EXIT_CODES[result.compatibility]


if __name__ == "__main__":
    raise SystemExit(main())
