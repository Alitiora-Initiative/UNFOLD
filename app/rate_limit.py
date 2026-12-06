"""Process-local request limits for inference-cost and abuse protection.

This is a last-line guard for a single API process. Production deployments with
multiple workers or instances should add a shared Redis-backed limiter.
"""
from collections import defaultdict, deque
from threading import RLock
from time import monotonic
import os


class SlidingWindowLimiter:
    def __init__(self, max_keys: int = 10000):
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = RLock()
        self._max_keys = max_keys

    def reset(self) -> None:
        """Clear state between isolated test cases or an explicit operator reset."""
        with self._lock:
            self._events.clear()

    def check(self, key: str, limit: int, window_seconds: int = 60) -> tuple[bool, int]:
        """Return (allowed, retry_after_seconds)."""
        now = monotonic()
        cutoff = now - window_seconds
        with self._lock:
            events = self._events[key]
            while events and events[0] <= cutoff:
                events.popleft()
            if len(events) >= limit:
                retry = max(1, int(window_seconds - (now - events[0])))
                return False, retry
            events.append(now)

            if len(self._events) > self._max_keys:
                stale = [bucket for bucket, entries in self._events.items()
                         if not entries or entries[-1] <= cutoff]
                for bucket in stale[: max(1, len(self._events) - self._max_keys)]:
                    self._events.pop(bucket, None)
                while len(self._events) > self._max_keys:
                    oldest = next(iter(self._events))
                    self._events.pop(oldest, None)
            return True, 0


limiter = SlidingWindowLimiter()


_LIMITS = {
    "materialize": ("UNFOLD_MATERIALIZE_RPM", 5),
    "code_generate": ("UNFOLD_CODE_GENERATE_RPM", 3),
    "code_refine": ("UNFOLD_CODE_REFINE_RPM", 10),
    "search": ("UNFOLD_SEARCH_RPM", 60),
}


def check_user_request(owner_id: str, action: str, ip_address: str | None) -> tuple[bool, int]:
    if action not in _LIMITS:
        raise ValueError("Unknown rate-limit action.")
    env_name, default = _LIMITS[action]
    try:
        limit = int(os.getenv(env_name, str(default)))
    except ValueError:
        limit = default
    limit = max(1, min(limit, 1000))
    # Include both the verified account and peer IP to make it harder to
    # bypass cost controls by creating several accounts from one client.
    client = ip_address or "unknown"
    key = f"{action}:{owner_id}:{client}"
    return limiter.check(key, limit=limit, window_seconds=60)
