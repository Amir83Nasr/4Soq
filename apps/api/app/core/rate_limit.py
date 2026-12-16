"""Login rate limit — in-memory by default, Redis when configured.

Single-process dev/small-deploy guard with an upgrade path: set REDIS_URL and
all replicas share one sliding window. Without it we keep the previous
in-memory buckets (documented limitation, same as before).
"""

from __future__ import annotations

import logging
import time
from collections import defaultdict
from typing import Protocol

log = logging.getLogger("charsooq.rate_limit")

_rate_buckets: dict[str, list[float]] = defaultdict(list)
RATE_LIMIT = 10
RATE_WINDOW_S = 60.0
# Hard bound on in-memory buckets so rotating usernames/addresses cannot grow
# memory without limit. Once full, stale buckets are pruned; new keys fail
# closed until space frees up.
MAX_BUCKETS = 10_000
_PRUNE_INTERVAL_S = 30.0
_last_prune = 0.0


def _prune_buckets(now: float) -> None:
    """Drop buckets whose newest attempt is outside the active window."""
    global _last_prune
    _last_prune = now
    cutoff = now - RATE_WINDOW_S
    stale = [key for key, stamps in _rate_buckets.items() if not stamps or stamps[-1] <= cutoff]
    for key in stale:
        del _rate_buckets[key]


class RateLimiter(Protocol):
    def is_limited(self, key: str) -> bool: ...


class MemoryRateLimiter:
    """Per-process sliding window — dev / single replica only."""

    def is_limited(self, key: str) -> bool:
        now = time.monotonic()
        if now - _last_prune >= _PRUNE_INTERVAL_S:
            _prune_buckets(now)
        bucket = [t for t in _rate_buckets.get(key, []) if now - t < RATE_WINDOW_S]
        if len(bucket) >= RATE_LIMIT:
            _rate_buckets[key] = bucket
            return True
        if key not in _rate_buckets and len(_rate_buckets) >= MAX_BUCKETS:
            _prune_buckets(now)
            if len(_rate_buckets) >= MAX_BUCKETS:
                return True
        bucket.append(now)
        _rate_buckets[key] = bucket
        return False


class RedisRateLimiter:
    """Shared sliding window via INCR+EXPIRE (fixed window, Redis-backed)."""

    def __init__(self, url: str) -> None:
        try:
            import redis  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError("redis package is required for REDIS_URL") from exc
        self._client = redis.Redis.from_url(url, socket_timeout=2.0)
        self._fallback = MemoryRateLimiter()

    def is_limited(self, key: str) -> bool:
        rkey = f"charsooq:ratelimit:{key}"
        try:
            count = self._client.incr(rkey)
            if count == 1:
                self._client.expire(rkey, int(RATE_WINDOW_S))
            return count > RATE_LIMIT
        except Exception:
            # Fail closed: keep throttling with the local window instead of
            # disabling login protection while Redis is unavailable.
            log.warning("redis rate-limit unavailable, using memory fallback", exc_info=True)
            return self._fallback.is_limited(key)


_limiter: RateLimiter | None = None


def get_limiter() -> RateLimiter:
    """Process-wide limiter — Redis when REDIS_URL is set, else memory."""
    global _limiter
    if _limiter is None:
        try:
            from app.core.config import get_settings

            url = get_settings().redis_url.strip()
        except Exception:
            url = ""
        if url:
            try:
                _limiter = RedisRateLimiter(url)
                log.info("rate limit: redis backend")
            except Exception:
                log.warning("rate limit: redis init failed, using memory", exc_info=True)
                _limiter = MemoryRateLimiter()
        else:
            _limiter = MemoryRateLimiter()
    return _limiter


def reset_rate_limits() -> None:
    """Test hook — clears in-memory login buckets between test clients."""
    global _limiter, _last_prune
    _rate_buckets.clear()
    _last_prune = 0.0
    _limiter = None


def rate_limited(key: str) -> bool:
    """Return True when `key` (IP or `ip:username`) exceeded the window."""
    return get_limiter().is_limited(key)


def login_rate_key(ip: str, username: str | None = None) -> str:
    """Pair bucket: IP plus the attempted username.

    A username-only bucket would let one attacker lock a legitimate account
    out from any address, so the pair stays the account-level guard.
    """
    # Bound the key length: the login schema caps usernames at 64 chars, and an
    # attacker must not be able to grow bucket keys with oversized input.
    name = (username or "").strip().lower()[:64]
    return f"{ip}:{name}" if name else ip


def login_ip_key(ip: str) -> str:
    """IP bucket: caps mass attempts that rotate usernames from one address.

    This is deliberately separate from the pair bucket: it never locks an
    account out for other clients, because it only throttles the offending
    address. The two buckets together implement "10/min per IP and username".
    """
    return f"ip:{ip}"
