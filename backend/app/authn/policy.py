"""Configurable session lifetime policy interface.

Production session lifetimes are not approved yet (G09). Callers and tests pass
an explicit ``SessionPolicy`` rather than hardcoding permanent production rules.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta


@dataclass(frozen=True, slots=True)
class SessionPolicy:
    """Bounds on how long an authentication session may remain valid."""

    absolute_timeout: timedelta = timedelta(hours=8)
    idle_timeout: timedelta | None = timedelta(minutes=30)
    # Throttle last_activity_at DB writes under concurrent requests without
    # weakening idle_timeout accuracy beyond this interval.
    touch_interval: timedelta = timedelta(minutes=1)

    def __post_init__(self) -> None:
        if self.absolute_timeout <= timedelta(0):
            raise ValueError("absolute_timeout must be positive.")
        if self.idle_timeout is not None and self.idle_timeout <= timedelta(0):
            raise ValueError("idle_timeout must be positive when set.")
        if self.touch_interval < timedelta(0):
            raise ValueError("touch_interval cannot be negative.")
        if self.idle_timeout is not None and self.touch_interval >= self.idle_timeout:
            raise ValueError("touch_interval must be shorter than idle_timeout.")
