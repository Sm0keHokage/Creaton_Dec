import time
import pytest
from unittest.mock import patch

from app.schema import LLMProvider, UsageInfo
from app.gateways.base import StreamResult
from app.schema import LLMRequest, Message, MessageRole


def _make_cb(failure_threshold: int = 3, cooldown_seconds: int = 60):
    from app.services.circuit_breaker import ProviderCircuitBreaker
    return ProviderCircuitBreaker(
        failure_threshold=failure_threshold,
        cooldown_seconds=cooldown_seconds,
    )


def test_initial_state_is_closed():
    cb = _make_cb()
    with patch("app.services.circuit_breaker.settings") as mock_settings:
        mock_settings.CIRCUIT_BREAKER_ENABLED = True
        assert cb.allow_request(LLMProvider.OPENAI) is True


def test_opens_after_threshold_failures():
    cb = _make_cb(failure_threshold=3)
    with patch("app.services.circuit_breaker.settings") as mock_settings:
        mock_settings.CIRCUIT_BREAKER_ENABLED = True
        for _ in range(3):
            cb.record_failure(LLMProvider.OPENAI)
        assert cb.allow_request(LLMProvider.OPENAI) is False


def test_resets_on_success():
    cb = _make_cb(failure_threshold=3)
    with patch("app.services.circuit_breaker.settings") as mock_settings:
        mock_settings.CIRCUIT_BREAKER_ENABLED = True
        cb.record_failure(LLMProvider.ANTHROPIC)
        cb.record_success(LLMProvider.ANTHROPIC)
        assert cb.allow_request(LLMProvider.ANTHROPIC) is True


def test_transitions_to_half_open_after_cooldown():
    from app.services.circuit_breaker import CircuitState

    cb = _make_cb(failure_threshold=2, cooldown_seconds=60)
    cb.record_failure(LLMProvider.GEMINI)
    cb.record_failure(LLMProvider.GEMINI)

    future_time = time.monotonic() + 61
    with patch("app.services.circuit_breaker.time.monotonic", return_value=future_time):
        state = cb.state_for(LLMProvider.GEMINI)

    assert state == CircuitState.HALF_OPEN


def test_half_open_allows_one_request():
    from app.services.circuit_breaker import CircuitState

    cb = _make_cb(failure_threshold=2, cooldown_seconds=60)
    cb.record_failure(LLMProvider.GEMINI)
    cb.record_failure(LLMProvider.GEMINI)

    future_time = time.monotonic() + 61
    with patch("app.services.circuit_breaker.time.monotonic", return_value=future_time):
        state = cb.state_for(LLMProvider.GEMINI)
        assert state == CircuitState.HALF_OPEN

        with patch("app.services.circuit_breaker.settings") as mock_settings:
            mock_settings.CIRCUIT_BREAKER_ENABLED = True
            assert cb.allow_request(LLMProvider.GEMINI) is True


def test_disabled_always_allows():
    cb = _make_cb(failure_threshold=2)
    with patch("app.services.circuit_breaker.settings") as mock_settings:
        mock_settings.CIRCUIT_BREAKER_ENABLED = False
        cb.record_failure(LLMProvider.OPENAI)
        cb.record_failure(LLMProvider.OPENAI)
        assert cb.allow_request(LLMProvider.OPENAI) is True


from app.admin.dependencies import create_admin_session_token, verify_admin_session_token


def test_valid_token_verifies():
    with patch("app.admin.dependencies.settings") as mock_settings:
        mock_settings.ADMIN.USERNAME = "admin"
        mock_settings.ADMIN.SECRET_TOKEN = "test-secret"
        mock_settings.ADMIN.SESSION_TTL = 86400

        token = create_admin_session_token("admin")
        assert verify_admin_session_token(token) is True


def test_expired_token_rejected():
    with patch("app.admin.dependencies.settings") as mock_settings:
        mock_settings.ADMIN.USERNAME = "admin"
        mock_settings.ADMIN.SECRET_TOKEN = "test-secret"
        mock_settings.ADMIN.SESSION_TTL = 86400

        past_time = int(time.time()) - 2 * 86400  # два дня назад
        with patch("app.admin.dependencies.time.time", return_value=float(past_time - 86400)):
            token = create_admin_session_token("admin")

        assert verify_admin_session_token(token) is False


def test_tampered_signature_rejected():
    with patch("app.admin.dependencies.settings") as mock_settings:
        mock_settings.ADMIN.USERNAME = "admin"
        mock_settings.ADMIN.SECRET_TOKEN = "test-secret"
        mock_settings.ADMIN.SESSION_TTL = 86400

        token = create_admin_session_token("admin")
        tampered = token[:-3] + "XXX"
        assert verify_admin_session_token(tampered) is False


def test_wrong_username_rejected():
    with patch("app.admin.dependencies.settings") as mock_settings:
        mock_settings.ADMIN.USERNAME = "admin"
        mock_settings.ADMIN.SECRET_TOKEN = "test-secret"
        mock_settings.ADMIN.SESSION_TTL = 86400

        token = create_admin_session_token("hacker")
        assert verify_admin_session_token(token) is False


def test_empty_token_rejected():
    assert verify_admin_session_token(None) is False
    assert verify_admin_session_token("") is False


def _make_request(provider: LLMProvider = LLMProvider.OPENAI) -> LLMRequest:
    return LLMRequest(
        messages=[Message(role=MessageRole.USER, content="Hello")],
        provider=provider,
    )


@pytest.mark.asyncio
async def test_stream_route_collects_usage(llm_router, mock_gateways):

    async def mock_stream_with_usage(*args, **kwargs):
        yield StreamResult(content="Hello ")
        yield StreamResult(
            content="world",
            usage=UsageInfo(prompt_tokens=10, completion_tokens=5, total_tokens=15),
        )

    mock_gateways[LLMProvider.OPENAI].stream = mock_stream_with_usage

    request = _make_request(provider=LLMProvider.OPENAI)

    chunks = []
    with patch("app.router.circuit_breaker") as mock_cb:
        mock_cb.allow_request.return_value = True
        mock_cb.record_success.return_value = None
        async for chunk in llm_router.stream_route(request):
            chunks.append(chunk)

    assert chunks, "Не получено ни одного чанка"

    last_chunk = chunks[-1]
    assert last_chunk.finished is True, "Последний чанк должен иметь finished=True"
    assert last_chunk.usage is not None, "Последний чанк должен содержать usage"
    assert last_chunk.usage.prompt_tokens == 10
    assert last_chunk.usage.completion_tokens == 5
    assert last_chunk.usage.total_tokens == 15
