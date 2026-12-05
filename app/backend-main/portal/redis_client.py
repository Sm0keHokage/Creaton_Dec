"""Redis: кэш популярности и блокировки фоновых задач.

Если Redis недоступен, сервис продолжает работать: кэш читается из БД, задача выполняется без блокировки.
"""

import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from redis.asyncio import Redis

from portal.config import get_settings

log = logging.getLogger(__name__)

_redis: Redis | None = None


def get_redis() -> Redis:
    global _redis
    if _redis is None:
        _redis = Redis.from_url(get_settings().redis_url, decode_responses=True, socket_timeout=1.0)
    return _redis


async def close_redis() -> None:
    global _redis
    if _redis is not None:
        await _redis.aclose()
    _redis = None


@asynccontextmanager
async def job_lock(name: str, ttl_seconds: int = 600) -> AsyncIterator[bool]:
    """Блокировка задачи между экземплярами сервиса. Отдаёт False, если задачу уже выполняет другой."""
    key = f"lock:{name}"
    token = uuid.uuid4().hex
    acquired = True
    redis_ok = True
    try:
        acquired = bool(await get_redis().set(key, token, nx=True, ex=ttl_seconds))
    except Exception as exc:  # noqa: BLE001
        redis_ok = False
        log.warning("redis lock unavailable, running %s without lock: %s", name, exc)
    try:
        yield acquired
    finally:
        if acquired and redis_ok:
            try:
                redis = get_redis()
                if await redis.get(key) == token:
                    await redis.delete(key)
            except Exception:  # noqa: BLE001
                pass
