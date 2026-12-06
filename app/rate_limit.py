"""Request limits for inference-cost and abuse protection.

Set REDIS_URL to share atomic sliding-window quotas across processes. Without it,
the service uses a bounded in-memory limiter suitable for local/single-process use.
"""
from collections import defaultdict, deque
from functools import lru_cache
from hashlib import sha256
from threading import RLock
from time import monotonic, time
from uuid import uuid4
import os


class RateLimitBackendUnavailable(RuntimeError):
    """The configured shared limiter could not be reached."""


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
                stale = [
                    bucket for bucket, entries in self._events.items()
                    if not entries or entries[-1] <= cutoff
                ]
                for bucket in stale[: max(1, len(self._events) - self._max_keys)]:
                    self._events.pop(bucket, None)
                while len(self._events) > self._max_keys:
                    self._events.pop(next(iter(self._events)), None)
            return True, 0


limiter = SlidingWindowLimiter()


_LIMITS = {
    "materialize": ("UNFOLD_MATERIALIZE_RPM", 5),
    "code_generate": ("UNFOLD_CODE_GENERATE_RPM", 3),
    "code_refine": ("UNFOLD_CODE_REFINE_RPM", 10),
    "search": ("UNFOLD_SEARCH_RPM", 60),
}


_REDIS_WINDOW_SCRIPT = r"""
local key = KEYS[1]
local now = tonumber(ARGV[1])
local cutoff = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local window_end = tonumber(ARGV[4])
local member = ARGV[5]
local ttl = tonumber(ARGV[6])

redis.call('ZREMRANGEBYSCORE', key, '-inf', cutoff)
local count = redis.call('ZCARD', key)

if count >= limit then
    local earliest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
    local retry = 1
    if earliest[2] then
        retry = math.ceil((tonumber(earliest[2]) + (window_end - now) - now) / 1000)
    end
    if retry < 1 then retry = 1 end
    return {0, retry}
end

redis.call('ZADD', key, now, member)
redis.call('EXPIRE', key, ttl)
return {1, 0}
"""


@lru_cache(maxsize=4)
def _redis_client(redis_url: str):
    try:
        from redis import Redis
        return Redis.from_url(
            redis_url,
            socket_connect_timeout=1.5,
            socket_timeout=1.5,
            health_check_interval=30,
            decode_responses=False,
        )
    except Exception as exc:
        raise RateLimitBackendUnavailable("Redis limiter could not be initialized.") from exc


def _check_redis(key: str, limit: int, window_seconds: int) -> tuple[bool, int]:
    redis_url = os.getenv("REDIS_URL", "").strip()
    now_ms = int(time() * 1000)
    window_ms = window_seconds * 1000
    cutoff_ms = now_ms - window_ms
    # Do not expose user IDs or IP addresses in Redis key names.
    digest = sha256(key.encode("utf-8")).hexdigest()
    redis_key = "unfold:ratelimit:" + digest
    member = str(now_ms) + ":" + uuid4().hex
    try:
        result = _redis_client(redis_url).eval(
            _REDIS_WINDOW_SCRIPT,
            1,
            redis_key,
            now_ms,
            cutoff_ms,
            limit,
            now_ms + window_ms,
            member,
            window_seconds + 5,
        )
        if not isinstance(result, (list, tuple)) or len(result) != 2:
            raise ValueError("Redis returned an invalid rate-limit result.")
        return bool(int(result[0])), max(0, int(result[1]))
    except RateLimitBackendUnavailable:
        raise
    except Exception as exc:
        raise RateLimitBackendUnavailable("The shared Redis rate-limit service is unavailable.") from exc


def check_user_request(owner_id: str, action: str, ip_address: str | None) -> tuple[bool, int]:
    if action not in _LIMITS:
        raise ValueError("Unknown rate-limit action.")
    env_name, default = _LIMITS[action]
    try:
        limit = int(os.getenv(env_name, str(default)))
    except ValueError:
        limit = default
    limit = max(1, min(limit, 1000))

    client = ip_address or "unknown"
    key = f"{action}:{owner_id}:{client}"
    redis_url = os.getenv("REDIS_URL", "").strip()
    if redis_url:
        return _check_redis(key, limit=limit, window_seconds=60)
    return limiter.check(key, limit=limit, window_seconds=60)
