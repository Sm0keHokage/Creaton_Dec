import time
from dataclasses import dataclass
from enum import StrEnum
from typing import Dict

from app.schema import LLMProvider
from app.settings import settings


class CircuitState(StrEnum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


@dataclass
class CircuitStatus:
    state: CircuitState = CircuitState.CLOSED
    failure_count: int = 0
    opened_at: float | None = None


class ProviderCircuitBreaker:
    def __init__(self, failure_threshold: int, cooldown_seconds: int):
        self.failure_threshold = failure_threshold
        self.cooldown_seconds = cooldown_seconds
        self._states: Dict[LLMProvider, CircuitStatus] = {}

    def state_for(self, provider: LLMProvider) -> CircuitState:
        status = self._states.setdefault(provider, CircuitStatus())
        if status.state == CircuitState.OPEN and status.opened_at is not None:
            if time.monotonic() - status.opened_at >= self.cooldown_seconds:
                status.state = CircuitState.HALF_OPEN
        return status.state

    def allow_request(self, provider: LLMProvider) -> bool:
        if not settings.CIRCUIT_BREAKER_ENABLED:
            return True
        return self.state_for(provider) != CircuitState.OPEN

    def record_success(self, provider: LLMProvider) -> None:
        self._states[provider] = CircuitStatus()

    def record_failure(self, provider: LLMProvider) -> None:
        status = self._states.setdefault(provider, CircuitStatus())
        status.failure_count += 1
        if status.failure_count >= self.failure_threshold:
            status.state = CircuitState.OPEN
            status.opened_at = time.monotonic()

    def snapshot(self) -> Dict[str, str]:
        return {
            provider.value: self.state_for(provider).value
            for provider in self._states
        }

    def reset(self) -> None:
        self._states.clear()


circuit_breaker = ProviderCircuitBreaker(
    settings.CIRCUIT_BREAKER_FAILURE_THRESHOLD,
    settings.CIRCUIT_BREAKER_COOLDOWN_SECONDS,
)
