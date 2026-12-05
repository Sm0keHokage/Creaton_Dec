import logging
from typing import Awaitable, Callable, TypeVar

from tenacity import (
    AsyncRetrying,
    retry,
    stop_after_attempt,
    wait_exponential,
    before_sleep_log,
)
from tenacity import retry_if_exception

from app.exceptions import (
    GatewayTimeoutError,
    GatewayRateLimitError,
    GatewayError,
    GatewayUnavailableError,
)

logger = logging.getLogger(__name__)

T = TypeVar("T")


def is_retryable_exception(exception):
    # если сервер лежит, повтор только задержит переключение на другой провайдер
    if isinstance(exception, GatewayUnavailableError):
        return False

    if isinstance(exception, (GatewayTimeoutError, GatewayRateLimitError)):
        return True

    if isinstance(exception, GatewayError):
        retryable_codes = {500, 502, 503, 504}
        return exception.status_code in retryable_codes

    return False


def _retry_kwargs(max_attempts: int, min_wait: float, max_wait: float) -> dict:
    return dict(
        retry=retry_if_exception(is_retryable_exception),
        stop=stop_after_attempt(max_attempts),
        wait=wait_exponential(
            multiplier=2,
            min=min_wait,
            max=max_wait,
        ),
        before_sleep=before_sleep_log(logger, logging.WARNING),
        reraise=True,
    )


def with_retry(max_attempts: int = 3, min_wait: float = 1.0, max_wait: float = 8.0):
    return retry(**_retry_kwargs(max_attempts, min_wait, max_wait))


async def call_with_retry(
    fn: Callable[[], Awaitable[T]],
    *,
    max_attempts: int = 3,
    min_wait: float = 1.0,
    max_wait: float = 8.0,
) -> T:
    # как with_retry, но число попыток можно задать для конкретного шлюза
    async for attempt in AsyncRetrying(
        **_retry_kwargs(max(1, max_attempts), min_wait, max_wait)
    ):
        with attempt:
            return await fn()
    raise AssertionError("unreachable")
