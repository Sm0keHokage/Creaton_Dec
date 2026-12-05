import pytest
from app.schema import LLMRequest, LLMProvider, Message, MessageRole, Priority
from app.exceptions import AllGatewaysFailedError
from app.gateways.base import StreamResult


@pytest.mark.asyncio
async def test_route_auto_uses_first_priority(llm_router, mock_gateways):
    request = LLMRequest(
        messages=[Message(role=MessageRole.USER, content="Hello")],
        provider=LLMProvider.AUTO,
        priority=Priority.BALANCED,
    )
    response = await llm_router.route(request)
    assert response.provider == LLMProvider.GEMINI
    assert response.content == "Response from gemini"


@pytest.mark.asyncio
async def test_route_explicit_provider(llm_router, mock_gateways):
    request = LLMRequest(
        messages=[Message(role=MessageRole.USER, content="Hello")],
        provider=LLMProvider.OPENAI,
    )
    response = await llm_router.route(request)
    assert response.provider == LLMProvider.OPENAI


@pytest.mark.asyncio
async def test_route_failover(llm_router, mock_gateways):
    from app.exceptions import GatewayError
    mock_gateways[LLMProvider.GEMINI].complete.side_effect = GatewayError(
        "Gemini down"
    )
    request = LLMRequest(
        messages=[Message(role=MessageRole.USER, content="Hello")],
        provider=LLMProvider.AUTO,
        priority=Priority.BALANCED,
    )
    response = await llm_router.route(request)
    assert response.provider == LLMProvider.OPENAI


@pytest.mark.asyncio
async def test_all_providers_fail(llm_router, mock_gateways):
    from app.exceptions import GatewayError
    for gateway in mock_gateways.values():
        gateway.complete.side_effect = GatewayError("Down")

    request = LLMRequest(
        messages=[Message(role=MessageRole.USER, content="Hello")],
        provider=LLMProvider.AUTO,
    )
    with pytest.raises(AllGatewaysFailedError):
        await llm_router.route(request)


@pytest.mark.asyncio
async def test_stream_route(llm_router):
    request = LLMRequest(
        messages=[Message(role=MessageRole.USER, content="Hello")],
        provider=LLMProvider.AUTO,
        stream=True,
    )
    chunks = []
    async for chunk in llm_router.stream_route(request):
        chunks.append(chunk)

    assert len(chunks) > 0
    assert chunks[-1].finished is True


@pytest.mark.asyncio
async def test_stream_route_all_providers_fail(llm_router, mock_gateways):
    async def failing_stream(*args, **kwargs):
        raise RuntimeError("stream down")
        yield StreamResult(content="")

    for gateway in mock_gateways.values():
        gateway.stream = failing_stream

    request = LLMRequest(
        messages=[Message(role=MessageRole.USER, content="Hello")],
        provider=LLMProvider.AUTO,
        stream=True,
    )

    with pytest.raises(AllGatewaysFailedError):
        async for _ in llm_router.stream_route(request):
            pass


@pytest.mark.asyncio
async def test_route_returns_requested_model_without_gateway_state(llm_router):
    request = LLMRequest(
        messages=[Message(role=MessageRole.USER, content="Hello")],
        provider=LLMProvider.OPENAI,
        model="custom-model",
    )

    response = await llm_router.route(request)

    assert response.model == "custom-model"
