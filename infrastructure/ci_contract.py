"""The committed API contract must be what the backend serves.

The frontend contract tests read ``web/tests/contract/openapi.json``; this checks that file
against the application. Run from ``backend/``: ``uv run python ../infrastructure/ci_contract.py``.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))

from app.main import app  # noqa: E402

committed = Path(__file__).resolve().parent.parent / "web" / "tests" / "contract" / "openapi.json"
expected = json.loads(committed.read_text(encoding="utf-8"))
served = json.loads(json.dumps(app.openapi()))
if served != expected:
    paths = set(served["paths"]) ^ set(expected["paths"])
    print("openapi.json differs from the application.", *sorted(paths)[:20], sep="\n")
    sys.exit(1)
print(f"openapi.json matches the application ({len(served['paths'])} paths).")
