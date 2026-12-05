from types import SimpleNamespace

import pytest

from app.security.rate_limiter import (
    InMemoryRateLimiter,
    RedisRateLimiter,
    build_rate_limiter,
)


class FakeRedis:
    def __init__(self):
        self.values = {}
        self.ttls = {}

    async def incr(self, key):
        self.values[key] = self.values.get(key, 0) + 1
        return self.values[key]

    async def expire(self, key, seconds):
        self.ttls[key] = seconds

    async def ttl(self, key):
        return self.ttls.get(key, 60)


@pytest.mark.asyncio
async def test_redis_rate_limiter_blocks_after_limit():
    limiter = RedisRateLimiter(
        redis_url="redis://localhost:6379/0",
        limit=1,
        client=FakeRedis(),
    )

    first = await limiter.check("client")
    second = await limiter.check("client")

    assert first.allowed is True
    assert second.allowed is False
    assert second.retry_after_seconds > 0


@pytest.mark.asyncio
async def test_redis_rate_limiter_fail_open_on_errors():
    class BrokenRedis:
        async def incr(self, key):
            raise RuntimeError("down")

    limiter = RedisRateLimiter(
        redis_url="redis://localhost:6379/0",
        limit=1,
        client=BrokenRedis(),
        failure_mode="fail_open",
    )

    result = await limiter.check("client")

    assert result.allowed is True


def test_build_rate_limiter_selects_backend():
    memory_settings = SimpleNamespace(
        RATE_LIMIT_BACKEND="memory",
        RATE_LIMIT_PER_MINUTE=10,
    )
    redis_settings = SimpleNamespace(
        RATE_LIMIT_BACKEND="redis",
        RATE_LIMIT_PER_MINUTE=10,
        REDIS_URL="redis://redis:6379/0",
        RATE_LIMIT_REDIS_FAILURE_MODE="fail_open",
    )

    assert isinstance(build_rate_limiter(memory_settings), InMemoryRateLimiter)
    assert isinstance(build_rate_limiter(redis_settings), RedisRateLimiter)
