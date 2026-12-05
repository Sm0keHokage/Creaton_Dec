import asyncio
import pytest
from unittest.mock import AsyncMock

from app.security.rate_limiter import InMemoryRateLimiter, RedisRateLimiter


@pytest.mark.asyncio
async def test_allows_requests_within_limit():
    limiter = InMemoryRateLimiter(limit=3, window_seconds=60)
    for _ in range(3):
        result = await limiter.check("user:1")
        assert result.allowed is True


@pytest.mark.asyncio
async def test_blocks_request_over_limit():
    limiter = InMemoryRateLimiter(limit=3, window_seconds=60)
    for _ in range(3):
        await limiter.check("user:2")
    result = await limiter.check("user:2")
    assert result.allowed is False


@pytest.mark.asyncio
async def test_retry_after_is_positive():
    limiter = InMemoryRateLimiter(limit=2, window_seconds=60)
    await limiter.check("user:3")
    await limiter.check("user:3")
    result = await limiter.check("user:3")
    assert result.allowed is False
    assert result.retry_after_seconds > 0


@pytest.mark.asyncio
async def test_reset_clears_state():
    limiter = InMemoryRateLimiter(limit=2, window_seconds=60)
    await limiter.check("user:4")
    await limiter.check("user:4")
    blocked = await limiter.check("user:4")
    assert blocked.allowed is False

    limiter.reset()

    result = await limiter.check("user:4")
    assert result.allowed is True


@pytest.mark.asyncio
async def test_different_keys_are_independent():
    limiter = InMemoryRateLimiter(limit=2, window_seconds=60)
    await limiter.check("key:a")
    await limiter.check("key:a")
    assert (await limiter.check("key:a")).allowed is False
    assert (await limiter.check("key:b")).allowed is True


@pytest.mark.asyncio
async def test_sliding_window_expires():
    limiter = InMemoryRateLimiter(limit=2, window_seconds=1)
    await limiter.check("user:5")
    await limiter.check("user:5")
    blocked = await limiter.check("user:5")
    assert blocked.allowed is False

    await asyncio.sleep(1.1)

    result = await limiter.check("user:5")
    assert result.allowed is True


def _make_mock_redis(incr_return: int, ttl_return: int = 30) -> AsyncMock:
    mock_redis = AsyncMock()
    mock_redis.incr = AsyncMock(return_value=incr_return)
    mock_redis.expire = AsyncMock()
    mock_redis.ttl = AsyncMock(return_value=ttl_return)
    return mock_redis


@pytest.mark.asyncio
async def test_redis_allows_first_request():
    mock_redis = _make_mock_redis(incr_return=1)
    limiter = RedisRateLimiter(
        redis_url="redis://localhost",
        limit=5,
        client=mock_redis,
    )
    result = await limiter.check("api:key1")
    assert result.allowed is True
    mock_redis.expire.assert_awaited_once()


@pytest.mark.asyncio
async def test_redis_blocks_over_limit():
    mock_redis = _make_mock_redis(incr_return=6, ttl_return=25)
    limiter = RedisRateLimiter(
        redis_url="redis://localhost",
        limit=5,
        client=mock_redis,
    )
    result = await limiter.check("api:key2")
    assert result.allowed is False
    assert result.retry_after_seconds >= 1


@pytest.mark.asyncio
async def test_redis_fail_open():
    mock_redis = AsyncMock()
    mock_redis.incr = AsyncMock(side_effect=ConnectionError("Redis unavailable"))
    limiter = RedisRateLimiter(
        redis_url="redis://localhost",
        limit=5,
        failure_mode="fail_open",
        client=mock_redis,
    )
    result = await limiter.check("api:key3")
    assert result.allowed is True


@pytest.mark.asyncio
async def test_redis_fail_closed():
    mock_redis = AsyncMock()
    mock_redis.incr = AsyncMock(side_effect=ConnectionError("Redis unavailable"))
    limiter = RedisRateLimiter(
        redis_url="redis://localhost",
        limit=5,
        failure_mode="fail_closed",
        client=mock_redis,
    )
    result = await limiter.check("api:key4")
    assert result.allowed is False
