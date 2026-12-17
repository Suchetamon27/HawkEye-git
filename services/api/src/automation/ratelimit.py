"""Tiny in-process sliding-window rate limiter.

One worker process, so an in-memory window is enough; the counters are advisory
abuse protection, not a security boundary (the allowlist and CSRF checks are).
"""

from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass


@dataclass
class Limit:
    limit: int
    window_s: int
    retry_after: int
    remaining: int
    allowed: bool = True


class RateLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def check(self, key: str, limit: int, window_s: int, *, now: float | None = None) -> Limit:
        now = now if now is not None else time.monotonic()
        cutoff = now - window_s
        with self._lock:
            hits = self._hits.setdefault(key, deque())
            while hits and hits[0] <= cutoff:
                hits.popleft()
            # `limit` requests are allowed per window; the next one is refused.
            if len(hits) >= limit:
                retry = max(1, int(window_s - (now - hits[0])) + 1)
                return Limit(limit, window_s, retry, 0, allowed=False)
            hits.append(now)
            return Limit(limit, window_s, 0, max(0, limit - len(hits)), allowed=True)

    def reset(self, key: str | None = None) -> None:
        with self._lock:
            if key is None:
                self._hits.clear()
            else:
                self._hits.pop(key, None)


limiter = RateLimiter()
