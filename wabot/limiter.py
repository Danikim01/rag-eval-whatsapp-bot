from collections import defaultdict, deque
from collections.abc import Callable
from enum import Enum


class Verdict(Enum):
    ALLOW = "allow"
    NOTIFY = "notify"
    DROP = "drop"


class SlidingWindowLimiter:
    def __init__(self, max_events: int, window_seconds: float, clock: Callable[[], float]):
        self._max = max_events
        self._window = window_seconds
        self._clock = clock
        self._events: defaultdict[str, deque[float]] = defaultdict(deque)
        self._notified: dict[str, float] = {}

    def check(self, key: str) -> Verdict:
        now = self._clock()
        events = self._events[key]
        while events and now - events[0] >= self._window:
            events.popleft()
        if len(events) < self._max:
            events.append(now)
            return Verdict.ALLOW
        last = self._notified.get(key)
        if last is None or now - last >= self._window:
            self._notified[key] = now
            return Verdict.NOTIFY
        return Verdict.DROP
