import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from unittest.mock import AsyncMock, MagicMock
from app.schema import LLMProvider, UsageInfo
from app.router import LLMRouter
from app.gateways.base import BaseLLMGateway
from app.gateways.base import StreamResult


def make_mock_gateway(provider: LLMProvider) -> MagicMock:
    gateway = MagicMock(spec=BaseLLMGateway)
    gateway.provider = provider
    gateway.default_model = f"{provider}-model"
    # как у внешних провайдеров: векторы считает только локальный слот
    gateway.embed_model = None

    async def mock_complete(*args, model=None, **kwargs):
        return (
            f"Response from {provider}",
            UsageInfo(prompt_tokens=10, completion_tokens=20, total_tokens=30),
            model or gateway.default_model,
        )

    gateway.complete = AsyncMock(side_effect=mock_complete)
    gateway.health_check = AsyncMock(return_value=(True, None))

    async def mock_stream(*args, **kwargs):
        for word in ["Hello ", "from ", f"{provider}"]:
            yield StreamResult(content=word)

    gateway.stream = mock_stream
    return gateway


@pytest.fixture
def mock_gateways():
    return {
        LLMProvider.OPENAI: make_mock_gateway(LLMProvider.OPENAI),
        LLMProvider.ANTHROPIC: make_mock_gateway(LLMProvider.ANTHROPIC),
        LLMProvider.GEMINI: make_mock_gateway(LLMProvider.GEMINI),
    }


@pytest.fixture
def llm_router(mock_gateways):
    return LLMRouter(mock_gateways)


@pytest_asyncio.fixture
async def client():
    from main import app

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test"
    ) as ac:
        yield ac
    app.dependency_overrides.clear()
