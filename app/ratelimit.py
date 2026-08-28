from __future__ import annotations

import threading
import time
from collections import deque


class GlobalRateLimiter:
    """Privacy-friendly process-local rate limit: stores timestamps only, never IPs."""

    def __init__(self, per_minute: int):
        self.per_minute = per_minute
        self._events: deque[float] = deque()
        self._lock = threading.Lock()

    def allow(self) -> bool:
        if self.per_minute <= 0:
            return True
        now = time.monotonic()
        cutoff = now - 60.0
        with self._lock:
            while self._events and self._events[0] < cutoff:
                self._events.popleft()
            if len(self._events) >= self.per_minute:
                return False
            self._events.append(now)
            return True
