"""Rate limiting for external APIs.

Dhan Data APIs: 5 requests/second and 100,000/day (docs.dhanhq.co/api/v2/rate-limits).
We default below both. The daily counter is persisted so restarts do not reset it.
"""
from __future__ import annotations

import json
import threading
import time
from collections import deque
from datetime import date
from pathlib import Path
from ..files import write_text


class DailyLimitReached(RuntimeError):
    pass


class RateLimiter:
    def __init__(
        self,
        per_second: float,
        per_day: int | None = None,
        state_file: Path | None = None,
        clock=time.monotonic,
        sleep=time.sleep,
    ) -> None:
        if per_second <= 0:
            raise ValueError("per_second must be positive")
        self.per_second = per_second
        self.per_day = per_day
        self.state_file = state_file
        self._clock = clock
        self._sleep = sleep
        self._window: deque[float] = deque()
        self._lock = threading.Lock()
        self._day, self._day_count = self._load_state()

    def _load_state(self) -> tuple[str, int]:
        today = date.today().isoformat()
        if self.state_file and self.state_file.exists():
            try:
                st = json.loads(self.state_file.read_text())
                if st.get("day") == today:
                    return today, int(st.get("count", 0))
            except (ValueError, OSError):
                pass
        return today, 0

    def _save_state(self) -> None:
        if self.state_file:
            self.state_file.parent.mkdir(parents=True, exist_ok=True)
            write_text(self.state_file, json.dumps({"day": self._day, "count": self._day_count}))

    @property
    def used_today(self) -> int:
        return self._day_count

    def acquire(self) -> None:
        with self._lock:
            today = date.today().isoformat()
            if today != self._day:
                self._day, self._day_count = today, 0
            if self.per_day is not None and self._day_count >= self.per_day:
                raise DailyLimitReached(f"daily request budget of {self.per_day} used up")
            # Sliding one-second window holding at most floor(per_second) calls.
            cap = max(1, int(self.per_second))
            while True:
                now = self._clock()
                while self._window and now - self._window[0] >= 1.0:
                    self._window.popleft()
                if len(self._window) < cap:
                    break
                self._sleep(1.0 - (now - self._window[0]) + 0.01)
            self._window.append(self._clock())
            self._day_count += 1
            if self._day_count % 50 == 0:
                self._save_state()

    def flush(self) -> None:
        with self._lock:
            self._save_state()


class MinInterval:
    """Simple 'at least N seconds between calls' throttle (used for NSE)."""

    def __init__(self, seconds: float, clock=time.monotonic, sleep=time.sleep) -> None:
        self.seconds = seconds
        self._clock = clock
        self._sleep = sleep
        self._last: float | None = None

    def wait(self) -> None:
        now = self._clock()
        if self._last is not None:
            gap = now - self._last
            if gap < self.seconds:
                self._sleep(self.seconds - gap)
        self._last = self._clock()
