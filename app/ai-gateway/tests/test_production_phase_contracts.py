import pytest

from app.admin.csrf import create_csrf_token, verify_csrf_token
from app.services.api_keys import api_key_prefix, hash_api_key
from app.services.circuit_breaker import ProviderCircuitBreaker, CircuitState
from app.schema import LLMProvider


def test_api_key_hash_does_not_store_plain_secret():
    secret = "agw_secret"
    digest = hash_api_key(secret)

    assert digest != secret
    assert len(digest) == 64
    assert api_key_prefix(secret) == "agw_secret"


def test_csrf_token_is_bound_to_session():
    session_token = "session-a"
    token = create_csrf_token(session_token)

    assert verify_csrf_token(session_token, token) is True
    assert verify_csrf_token("session-b", token) is False


def test_provider_circuit_breaker_opens_after_threshold():
    breaker = ProviderCircuitBreaker(failure_threshold=2, cooldown_seconds=60)

    assert breaker.allow_request(LLMProvider.OPENAI) is True
    breaker.record_failure(LLMProvider.OPENAI)
    assert breaker.state_for(LLMProvider.OPENAI) == CircuitState.CLOSED
    breaker.record_failure(LLMProvider.OPENAI)

    assert breaker.state_for(LLMProvider.OPENAI) == CircuitState.OPEN
    assert breaker.allow_request(LLMProvider.OPENAI) is False


@pytest.mark.asyncio
async def test_request_id_header_is_returned(client):
    response = await client.get("/metrics", headers={"X-Request-ID": "trace-123"})

    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == "trace-123"
