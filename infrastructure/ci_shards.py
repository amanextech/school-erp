"""Backend CI test partition (RISK-009).

Every ``backend/tests/test_*.py`` file must be in exactly one shard of
``ci-backend-shards.json``; anything else fails the run. ``selections`` (Fast CI smoke,
Recovery CI) repeat files from the shards and replace none of them. Standard library only.

    python infrastructure/ci_shards.py            # check, and list the shards
    python infrastructure/ci_shards.py --matrix full    # or smoke: print the job matrix
    python infrastructure/ci_shards.py --files application-1
"""

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "infrastructure" / "ci-backend-shards.json"


def problems(manifest: dict, present: set[str]) -> list[str]:
    shards = manifest["shards"]
    listed = Counter(name for files in shards.values() for name in files)
    found = [f"not in any shard: {name}" for name in sorted(present - set(listed))]
    found += [f"listed but missing: {name}" for name in sorted(set(listed) - present)]
    found += [f"listed {count} times: {name}" for name, count in sorted(listed.items()) if count > 1]
    found += [f"empty shard: {shard}" for shard, files in shards.items() if not files]
    for selection, files in manifest["selections"].items():
        if selection in shards:
            found.append(f"selection and shard share a name: {selection}")
        if not files:
            found.append(f"empty selection: {selection}")
        found += [f"{selection} names a missing file: {name}" for name in sorted(set(files) - present)]
    return found


def main(arguments: list[str]) -> int:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    tests = ROOT / "backend" / "tests"
    # Both names pytest collects by default, at any depth.
    present = {
        path.relative_to(ROOT / "backend").as_posix()
        for pattern in ("test_*.py", "*_test.py")
        for path in tests.rglob(pattern)
    }
    found = problems(manifest, present)
    if found:
        print("\n".join(found), file=sys.stderr)
        return 1
    shards = manifest["shards"]
    if arguments in (["--matrix", "full"], ["--matrix", "smoke"]):
        names = list(shards) if arguments[1] == "full" else ["smoke"]
        print(json.dumps({"include": [{"shard": name} for name in names]}, separators=(",", ":")))
    elif len(arguments) == 2 and arguments[0] == "--files":
        print("\n".join({**shards, **manifest["selections"]}[arguments[1]]))
    elif not arguments:
        for shard, files in shards.items():
            print(f"{shard}: {len(files)} files")
        print(f"{len(present)} test files, each in exactly one shard.")
    else:
        print(__doc__, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
