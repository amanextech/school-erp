#!/usr/bin/env python3
"""Bounded, read-only Linux verification harness for ChronySocketTimeSource (R2-04).

Run inside the backend container (or as mapped host UID 110000 for container UID 10001) on the
target Linux host to verify the restricted Chrony tracking socket using the real application
class. Never connects to anything other than the specified local Unix socket.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

# Allow running directly from the repository root or backend/.
_BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.authz.clock import ChronySocketTimeSource, TimeUnavailable  # noqa: E402

DEFAULT_SOCKET = "/run/user/1000/veenakshara-clock-monitor/tracking.sock"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Read-only check of the restricted Chrony tracking Unix socket."
    )
    parser.add_argument("--socket", default=DEFAULT_SOCKET, help="Absolute path to tracking.sock")
    parser.add_argument("--timeout", type=float, default=2.0, help="Socket timeout in seconds")
    args = parser.parse_args(argv)

    if args.timeout <= 0:
        print("ERROR: --timeout must be a positive number.", file=sys.stderr)
        return 2

    source = ChronySocketTimeSource(args.socket, timeout=args.timeout)
    started = time.monotonic()
    try:
        reading = source.read()
    except TimeUnavailable as exc:
        elapsed_ms = (time.monotonic() - started) * 1000.0
        print(f"FAIL elapsed_ms={elapsed_ms:.1f} reason={exc}", file=sys.stderr)
        return 1

    elapsed_ms = (time.monotonic() - started) * 1000.0
    print(
        f"OK source={source.name} utc={reading.time.isoformat()} "
        f"error_bound_s={reading.error:.6f} elapsed_ms={elapsed_ms:.1f}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
