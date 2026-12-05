import time
from collections import deque
from dataclasses import dataclass
from typing import Deque, Dict


@dataclass
class RateLimitResult:
    allowed: bool
    retry_after_seconds: int = 0


class InMemoryRateLimiter:
    """Simple per-process sliding-window limiter.

    This protects a single app process. For multi-worker deployments, replace
    it with a Redis-backed limiter using the same `check` contract.
    """

    def __init__(self, limit: int, window_seconds: int = 60):
        self.limit = limit
        self.window_seconds = window_seconds
        self._hits: Dict[str, Deque[float]] = {}

    async def check(self, key: str) -> RateLimitResult:
        now = time.monotonic()
        cutoff = now - self.window_seconds

        bucket = self._hits.get(key)

        if bucket is not None:
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if not bucket:
                del self._hits[key]
                bucket = None

        if bucket is not None and len(bucket) >= self.limit:
            retry_after = int(max(1, self.window_seconds - (now - bucket[0])))
            return RateLimitResult(False, retry_after)

        if bucket is None:
            bucket = deque()
            self._hits[key] = bucket

        bucket.append(now)
        return RateLimitResult(True)

    def reset(self) -> None:
        self._hits.clear()


class RedisRateLimiter:
    """Redis-backed fixed-window limiter for multi-worker deployments."""

    def __init__(
        self,
        *,
        redis_url: str,
        limit: int,
        window_seconds: int = 60,
        failure_mode: str = "fail_open",
        client=None,
    ):
        self.redis_url = redis_url
        self.limit = limit
        self.window_seconds = window_seconds
        self.failure_mode = failure_mode
        self._client = client

    async def _get_client(self):
        if self._client is None:
            try:
                from redis.asyncio import Redis
            except ImportError as exc:
                raise RuntimeError(
                    "redis package is required for RATE_LIMIT_BACKEND=redis"
                ) from exc
            self._client = Redis.from_url(
                self.redis_url,
                encoding="utf-8",
                decode_responses=True,
            )
        return self._client

    async def check(self, key: str) -> RateLimitResult:
        redis_key = f"rate_limit:{key}:{int(time.time() // self.window_seconds)}"
        try:
            client = await self._get_client()
            count = await client.incr(redis_key)
            if int(count) == 1:
                await client.expire(redis_key, self.window_seconds)
            if int(count) > self.limit:
                ttl = await client.ttl(redis_key)
                return RateLimitResult(False, max(1, int(ttl)))
            return RateLimitResult(True)
        except Exception:
            if self.failure_mode == "fail_closed":
                return RateLimitResult(False, self.window_seconds)
            return RateLimitResult(True)

    def reset(self) -> None:
        self._client = None


def build_rate_limiter(settings):
    if settings.RATE_LIMIT_BACKEND.lower() == "redis":
        return RedisRateLimiter(
            redis_url=settings.REDIS_URL,
            limit=settings.RATE_LIMIT_PER_MINUTE,
            failure_mode=settings.RATE_LIMIT_REDIS_FAILURE_MODE,
        )
    return InMemoryRateLimiter(settings.RATE_LIMIT_PER_MINUTE)
