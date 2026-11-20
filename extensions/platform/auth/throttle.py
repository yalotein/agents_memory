"""Per-key sliding-window failure counter (login failures; P3-11 mail requests).

shortcut: state lives in this process only, so limits multiply by the worker
count and reset on restart; move to Postgres (like ``auth_mail_log``) if the
platform ever runs more than one worker.
"""

from __future__ import annotations

import math
import threading
import time
from collections import OrderedDict, deque


class KeyedWindow:
    """At most ``limit`` failures per key within ``window_s`` seconds."""

    def __init__(self, limit: int, window_s: float, max_keys: int = 10_000) -> None:
        self.limit, self.window_s, self.max_keys = limit, window_s, max_keys
        self._hits: OrderedDict[str, deque[float]] = OrderedDict()
        self._lock = threading.Lock()

    def _live(self, key: str, now: float) -> deque[float] | None:
        hits = self._hits.get(key)
        while hits and hits[0] <= now - self.window_s:
            hits.popleft()
        return hits

    def blocked(self, key: str) -> int | None:
        """Seconds to wait while ``key`` is at the limit, else None."""
        with self._lock:
            now = time.monotonic()
            hits = self._live(key, now)
            if not hits or len(hits) < self.limit:
                return None
            return max(1, math.ceil(hits[-self.limit] + self.window_s - now))

    def record_failure(self, key: str) -> None:
        with self._lock:
            now = time.monotonic()
            hits = self._live(key, now)
            if hits is None:
                hits = self._hits[key] = deque()
            hits.append(now)
            self._hits.move_to_end(key)
            while len(self._hits) > self.max_keys:  # bounded memory: forget the stalest key
                self._hits.popitem(last=False)
