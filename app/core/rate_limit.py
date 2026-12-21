"""
An in-memory sliding-window rate limiter.

Kept in the app process, like the demo's per-IP limit: the app runs as a single uvicorn process,
so one copy of the counts sees every request. A restart forgets them.
"""
import threading
import time
from collections import defaultdict, deque
from typing import Deque, Dict, Hashable


class SlidingWindowLimiter:
    """Allows at most `max_events` events per key in any `window_seconds`."""

    def __init__(self, max_events: int, window_seconds: float) -> None:
        self.max_events = max_events
        self.window_seconds = window_seconds
        self._events: Dict[Hashable, Deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _recent(self, key: Hashable, now: float) -> Deque[float]:
        """The key's events still inside the window; drops the key when none are left. Call under the lock."""
        events = self._events.get(key)
        if events is None:
            return deque()
        while events and now - events[0] > self.window_seconds:
            events.popleft()
        if not events:
            # So keys that stopped coming (e.g. made-up emails) don't stay in memory
            del self._events[key]
        return events

    def hit(self, key: Hashable) -> bool:
        """Records an event for `key` and returns True, or returns False (recording nothing) when it is over the limit."""
        now = time.monotonic()
        with self._lock:
            if len(self._recent(key, now)) >= self.max_events:
                return False
            self._events[key].append(now)
            return True

    def blocked(self, key: Hashable) -> bool:
        """True when `key` has used up the window's events. Records nothing."""
        now = time.monotonic()
        with self._lock:
            return len(self._recent(key, now)) >= self.max_events

    def reset(self, key: Hashable) -> None:
        """Forgets the events of `key`."""
        with self._lock:
            self._events.pop(key, None)

    def clear(self) -> None:
        """Forgets every key (tests)."""
        with self._lock:
            self._events.clear()

    def __len__(self) -> int:
        """The number of keys currently held."""
        with self._lock:
            return len(self._events)
