#!/usr/bin/env python3
"""Generate a reproducible release identity manifest for VEENAKSHARA backend builds (UAT-003B-002).

Never labels an uncommitted working tree as a clean approved commit: when the repository
has uncommitted or untracked changes, ``working_tree_dirty`` is ``true`` and
``release_status`` is ``"uncommitted-local-snapshot"``. Pass ``--require-clean`` in CI
or release builds to refuse dirty trees.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    ).stdout.strip()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _packaged_backend_files() -> list[Path]:
    files: list[Path] = []
    for name in ("pyproject.toml", "uv.lock", "alembic.ini"):
        candidate = BACKEND_DIR / name
        if candidate.is_file():
            files.append(candidate)
    for folder in ("app", "migrations"):
        root = BACKEND_DIR / folder
        if not root.is_dir():
            continue
        for item in root.rglob("*"):
            if not item.is_file():
                continue
            if "__pycache__" in item.parts or item.suffix in (".pyc", ".pyo"):
                continue
            files.append(item)
    return sorted(files, key=lambda p: p.relative_to(BACKEND_DIR).as_posix())


def build_manifest(*, require_clean: bool = False) -> dict[str, object]:
    from app.db.migration_graph import single_head

    head_sha = _git("rev-parse", "HEAD")
    dirty_lines = [line for line in _git("status", "--porcelain").splitlines() if line.strip()]
    is_dirty = bool(dirty_lines)
    if require_clean and is_dirty:
        raise RuntimeError(
            f"Refusing to generate clean release identity: working tree has {len(dirty_lines)} uncommitted/untracked entries."
        )

    files = _packaged_backend_files()
    manifest_hasher = hashlib.sha256()
    for path in files:
        rel = path.relative_to(BACKEND_DIR).as_posix()
        manifest_hasher.update(f"{_sha256_file(path)}  {rel}\n".encode("utf-8"))

    lockfile = BACKEND_DIR / "uv.lock"
    return {
        "schema_version": 1,
        "source_revision": head_sha if not is_dirty else f"{head_sha}-dirty",
        "base_git_commit": head_sha,
        "working_tree_dirty": is_dirty,
        "release_status": "uncommitted-local-snapshot" if is_dirty else "clean-commit",
        "migration_head": single_head(),
        "lockfile_sha256": _sha256_file(lockfile) if lockfile.is_file() else "",
        "source_manifest_sha256": manifest_hasher.hexdigest(),
        "packaged_file_count": len(files),
        "generated_at_utc": datetime.now(UTC).isoformat(),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate backend release-identity.json.")
    parser.add_argument("--output", required=True, help="Path to write release-identity.json")
    parser.add_argument(
        "--require-clean",
        action="store_true",
        help="Fail closed if the Git working tree has uncommitted or untracked changes.",
    )
    args = parser.parse_args(argv)

    manifest = build_manifest(require_clean=args.require_clean)
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(
        f"Wrote {out} release_status={manifest['release_status']} "
        f"source_revision={manifest['source_revision']} "
        f"migration_head={manifest['migration_head']} "
        f"files={manifest['packaged_file_count']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
