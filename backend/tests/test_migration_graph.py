"""PAR-003: graph-aware migration validation and the read-only schema preflight.

These tests build synthetic revision graphs in temporary copies of the migrations
directory. They never connect to a database (the persistent-target refusal is raised
before a connection is attempted), so they run anywhere.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from app.db.config import DatabaseSettings
from app.db.migration_graph import (
    BASELINE,
    HeadState,
    MigrationGraphError,
    Workstream,
    analyze_heads,
    single_head,
    workstream_of,
)
from app.db.safety import UnsafeTargetError
from app.db.schema_preflight import Compatibility, classify

BACKEND = Path(__file__).resolve().parents[1]


def _graph(tmp_path: Path, *revisions: tuple[str, str | tuple[str, ...]]) -> Path:
    """A copy of the baseline migrations plus synthetic revisions (id, down_revision)."""
    scripts = tmp_path / "migrations"
    # Only the activated baseline (0001-0035) is copied: real later revisions of either workstream
    # must not collide with the synthetic ones that stand in for them.
    later = ("003[6-9]_*", "00[4-9][0-9]_*", "0[1-9][0-9][0-9]_*")
    shutil.copytree(BACKEND / "migrations", scripts, ignore=shutil.ignore_patterns("__pycache__", *later))
    for revision, down in revisions:
        (scripts / "versions" / f"{revision}_synthetic.py").write_text(
            f"revision = {revision!r}\ndown_revision = {down!r}\n"
            "def upgrade():\n    pass\n\ndef downgrade():\n    pass\n",
            encoding="utf-8",
        )
    return scripts


def _script(location: Path) -> ScriptDirectory:
    return ScriptDirectory(str(location))


def test_real_history_is_one_head_and_the_baseline_is_historical() -> None:
    script = ScriptDirectory(str(BACKEND / "migrations"))
    analysis = analyze_heads(script)
    assert analysis.state is HeadState.SINGLE, analysis.describe()
    assert single_head(script) == analysis.heads[0]
    assert workstream_of("0001", script) is Workstream.BASELINE
    assert workstream_of(BASELINE, script) is Workstream.BASELINE
    # The baseline lineage is a straight line of the 35 activated revisions.
    lineage = [r.revision for r in script.walk_revisions(base="base", head=BASELINE)]
    assert sorted(lineage) == [f"{n:04d}" for n in range(1, 36)]


def test_asus_descending_chain_is_a_single_valid_head(tmp_path: Path) -> None:
    scripts = _graph(tmp_path, ("0999", BASELINE), ("0998", "0999"), ("0997", "0998"))
    script = _script(scripts)
    analysis = analyze_heads(script)
    assert analysis.state is HeadState.SINGLE, analysis.describe()
    assert single_head(script) == "0997"
    assert workstream_of("0997", script) is Workstream.ASUS


def test_acer_ascending_chain_is_a_single_valid_head(tmp_path: Path) -> None:
    script = _script(_graph(tmp_path, ("0036", BASELINE), ("0037", "0036")))
    assert single_head(script) == "0037"
    assert workstream_of("0037", script) is Workstream.ACER


def test_one_head_per_workstream_is_legitimate_but_ambiguous_as_a_target(tmp_path: Path) -> None:
    script = _script(_graph(tmp_path, ("0036", BASELINE), ("0037", "0036"), ("0999", BASELINE), ("0998", "0999")))
    analysis = analyze_heads(script)
    assert analysis.state is HeadState.PARALLEL, analysis.describe()
    assert analysis.by_workstream == {"acer": "0037", "asus": "0998"}
    with pytest.raises(MigrationGraphError, match="Ambiguous migration target"):
        single_head(script)


def test_a_reviewed_merge_revision_returns_to_a_single_head(tmp_path: Path) -> None:
    script = _script(_graph(tmp_path, ("0036", BASELINE), ("0999", BASELINE), ("0037", ("0036", "0999"))))
    analysis = analyze_heads(script)
    assert analysis.state is HeadState.SINGLE, analysis.describe()
    assert analysis.heads == ("0037",)


def test_either_workstream_may_build_on_integrated_history(tmp_path: Path) -> None:
    base = (("0036", BASELINE), ("0999", BASELINE), ("0037", ("0036", "0999")))
    after = _script(_graph(tmp_path / "a", *base, ("0998", "0037")))
    assert analyze_heads(after).state is HeadState.SINGLE, analyze_heads(after).describe()
    both = _script(_graph(tmp_path / "b", *base, ("0038", "0037"), ("0998", "0037")))
    assert analyze_heads(both).state is HeadState.PARALLEL, analyze_heads(both).describe()


@pytest.mark.parametrize(
    ("revisions", "fragment"),
    [
        # Two heads in one workstream.
        ((("0999", BASELINE), ("0998", BASELINE)), "two heads in the asus workstream"),
        # A Student revision resting on Acer's history before integration.
        ((("0036", BASELINE), ("0999", "0036")), "another workstream's history"),
        # An Acer revision resting on the Student history.
        ((("0999", BASELINE), ("0036", "0999")), "another workstream's history"),
        # A head that belongs to no workstream.
        ((("zz_unknown", BASELINE),), "outside every workstream range"),
        # A head from a different root: it does not descend from the baseline.
        ((("0500", None),), "does not descend from baseline"),
    ],
)
def test_invalid_graphs_are_detected(tmp_path: Path, revisions, fragment: str) -> None:
    script = _script(_graph(tmp_path, *revisions))
    analysis = analyze_heads(script)
    assert analysis.state is HeadState.INVALID, analysis.describe()
    assert fragment in " ".join(analysis.problems)
    with pytest.raises(MigrationGraphError, match="Invalid migration graph"):
        single_head(script)


# --- The single sequential convention for new revisions (0044 onwards) ---


def _current_graph(tmp_path: Path, *revisions: tuple[str, str | tuple[str, ...]]) -> Path:
    """A copy of the real history up to 0043 plus synthetic revisions."""
    scripts = _graph(tmp_path)
    for source in (BACKEND / "migrations" / "versions").glob("[0-9]*.py"):
        if source.name[:4] <= "0043" or source.name[:4] >= "0989":
            shutil.copy(source, scripts / "versions" / source.name)
    for revision, down in revisions:
        (scripts / "versions" / f"{revision}_synthetic.py").write_text(
            f"revision = {revision!r}\ndown_revision = {down!r}\n"
            "def upgrade():\n    pass\n\ndef downgrade():\n    pass\n",
            encoding="utf-8",
        )
    return scripts


def test_sequential_revisions_follow_the_integrated_history(tmp_path: Path) -> None:
    script = _script(_current_graph(tmp_path, ("0044", "0043"), ("0045", "0044")))
    analysis = analyze_heads(script)
    assert analysis.state is HeadState.SINGLE, analysis.describe()
    assert single_head(script) == "0045"
    assert workstream_of("0044", script) is Workstream.SEQUENTIAL


@pytest.mark.parametrize(
    ("revisions", "fragment"),
    [
        ((("0045", "0043"),), "0045 must follow 0044 alone"),  # a skipped number
        ((("0044", "0042"),), "0044 must follow 0043 alone"),  # a branch
        ((("0044", "0043"), ("0045", "0043")), "0045 must follow 0044 alone"),
        ((("0044", ("0043", "0989")),), "0044 must follow 0043 alone"),  # a merge
        ((("0988", "0043"),), "outside every workstream range"),  # new descending number
    ],
)
def test_new_revisions_outside_the_sequence_are_refused(tmp_path: Path, revisions, fragment: str) -> None:
    analysis = analyze_heads(_script(_current_graph(tmp_path, *revisions)))
    assert analysis.state is HeadState.INVALID, analysis.describe()
    assert fragment in " ".join(analysis.problems)


# --- Schema preflight: classification only, no database ---


def test_preflight_classifies_a_database_against_this_checkout() -> None:
    script = ScriptDirectory(str(BACKEND / "migrations"))
    head = single_head(script)
    assert classify([head], script).compatibility is Compatibility.CURRENT
    assert classify([], script).compatibility is Compatibility.UNVERSIONED
    behind = classify(["0034"], script)
    assert behind.compatibility is Compatibility.BEHIND
    assert "0034" in behind.message
    foreign = classify(["0899"], script)  # a revision this checkout does not have yet
    assert foreign.compatibility is Compatibility.FOREIGN
    assert "sequential" in foreign.message and "not corruption" in foreign.message
    assert classify(["0034", head], script).compatibility is Compatibility.FOREIGN


def test_preflight_follows_the_graph_when_a_workstream_adds_revisions(tmp_path: Path) -> None:
    script = _script(_graph(tmp_path, ("0999", BASELINE), ("0998", "0999")))
    assert classify(["0998"], script).compatibility is Compatibility.CURRENT
    assert classify(["0999"], script).compatibility is Compatibility.BEHIND
    assert classify([BASELINE], script).compatibility is Compatibility.BEHIND
    # A later revision is foreign here, whatever its number: it is not in this graph.
    other = classify(["0037"], script)
    assert other.compatibility is Compatibility.FOREIGN


def test_preflight_refuses_to_judge_an_ambiguous_checkout(tmp_path: Path) -> None:
    script = _script(_graph(tmp_path, ("0036", BASELINE), ("0999", BASELINE)))
    assert classify([BASELINE], script).compatibility is Compatibility.GRAPH


# --- Persistent targets are never migrated from an ambiguous graph ---

PERSISTENT_ENV = {
    "SCHOOL_ERP_ENV_CLASS": "persistent_local_dev",
    "SCHOOL_ERP_PERSISTENT_MIGRATION_APPROVED": "1",
    "SCHOOL_ERP_PERSISTENT_MIGRATION_TARGET": "school_erp_dev",
    "SCHOOL_ERP_PERSISTENT_BACKUP_VERIFIED": "1",
}


def _persistent_config(scripts: Path) -> Config:
    config = Config(str(BACKEND / "alembic.ini"), cmd_opts=SimpleNamespace(x=[]))
    config.set_main_option("script_location", str(scripts))
    config.attributes["settings"] = DatabaseSettings(
        host="127.0.0.1", port=3306, database="school_erp_dev", user="u", password="p"
    )
    config.attributes["env"] = PERSISTENT_ENV
    return config


def test_parallel_heads_are_refused_for_a_persistent_database_before_any_connection(
    tmp_path: Path,
) -> None:
    scripts = _graph(tmp_path, ("0036", BASELINE), ("0999", BASELINE))
    # 'heads' names both histories explicitly; the guard still refuses a persistent target.
    with pytest.raises(UnsafeTargetError, match="ambiguous or invalid migration graph"):
        command.upgrade(_persistent_config(scripts), "heads")


def test_an_invalid_graph_is_refused_for_a_persistent_database(tmp_path: Path) -> None:
    scripts = _graph(tmp_path, ("0999", BASELINE), ("0998", BASELINE))
    with pytest.raises(UnsafeTargetError, match="ambiguous or invalid migration graph"):
        command.upgrade(_persistent_config(scripts), "heads")


def test_unapproved_persistent_target_is_still_refused_first(tmp_path: Path) -> None:
    scripts = _graph(tmp_path, ("0999", BASELINE))
    config = _persistent_config(scripts)
    config.attributes["env"] = {"SCHOOL_ERP_ENV_CLASS": "persistent_local_dev"}
    with pytest.raises(UnsafeTargetError, match="without explicit persistent migration approval"):
        command.upgrade(config, "head")


# --- The preflight against a real (disposable) database ---


@pytest.mark.integration
def test_preflight_reads_a_disposable_database_without_changing_it(
    migrator_test_settings: DatabaseSettings, migrator_engine
) -> None:
    from app.db.schema_preflight import main, read_database_revisions
    from tests.test_db_migrations import HEAD, _head_config, _reset_disposable_schema

    config = _head_config(migrator_test_settings)
    # Test the original historical behind state (0034) by upgrading an empty schema directly to
    # 0034 first — avoiding downgrade across immutable activated migration 0044 (whose downgrade
    # has a known FK-ordering defect: deletes seeded permissions before dropping
    # role_template_permission). Backup restoration remains the approved recovery mechanism.
    _reset_disposable_schema(migrator_engine)
    command.upgrade(config, "0034")
    assert read_database_revisions() == ["0034"]
    assert main([]) == 2  # behind: an upgrade is pending, nothing was changed
    assert main(["--allow-behind"]) == 0
    assert read_database_revisions() == ["0034"]

    command.upgrade(config, "head")
    assert read_database_revisions() == [HEAD]
    assert classify(read_database_revisions()).compatibility is Compatibility.CURRENT
    assert main([]) == 0
