"""Clock abstraction.

Production uses wall-clock time. Tests and the evaluation harness can use a
virtual clock that is shared with the in-process simulator, so a 20 s
verification wait takes no real time but is still recorded as 20 s.
"""
from __future__ import annotations

import time
from datetime import datetime, timezone


class Clock:
    def now(self) -> float:
        return time.time()

    def sleep(self, seconds: float) -> None:
        if seconds > 0:
            time.sleep(seconds)

    def iso(self, ts: float | None = None) -> str:
        ts = self.now() if ts is None else ts
        return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat(timespec="seconds")


class VirtualClock(Clock):
    def __init__(self, start: float | None = None):
        self._t = time.time() if start is None else start

    def now(self) -> float:
        return self._t

    def sleep(self, seconds: float) -> None:
        if seconds > 0:
            self._t += seconds

    advance = sleep


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat(timespec="seconds")
