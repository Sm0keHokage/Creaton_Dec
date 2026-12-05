import asyncio
import importlib.util
import json
import socket
import time
from pathlib import Path

import aiohttp
import pytest
import pytest_asyncio
from aiohttp import web
from pydantic import ValidationError

from app.exceptions import (
    GatewayError,
    GatewayTimeoutError,
    GatewayUnavailableError,
    ProviderNotConfiguredError,
)
from app.gateways.base import StreamResult
from app.gateways.gemini_gateway import GeminiGateway
from app.gateways.local_gateway import LocalLLMGateway
from app.prompt_renderer import render_prompt
from app.router import LLMRouter
from app.schema import (
    LLMProvider,
    LLMRequest,
    Message,
    MessageRole,
    ResponseFormat,
    ResponseFormatType,
)
from app.settings import ThinkingControl, settings
from tests.conftest import make_mock_gateway

ROOT = Path(__file__).resolve().parent.parent

SCHEMA = {
    "type": "object",
    "properties": {"service_id": {"type": "string", "enum": ["hr_2ndfl", "free_form"]}},
    "required": ["service_id"],
    "additionalProperties": False,
}
JSON_SCHEMA_FORMAT = {
    "type": "json_schema",
    "json_schema": {"name": "answer", "schema": SCHEMA},
}


def user(text: str = "Привет") -> list:
    return [Message(role=MessageRole.USER, content=text)]


def test_response_format_json_schema_requires_schema():
    with pytest.raises(ValidationError):
        ResponseFormat(type="json_schema")
    with pytest.raises(ValidationError):
        ResponseFormat(type="json_object", json_schema={"schema": SCHEMA})


def test_response_format_to_openai_keeps_schema_key():
    fmt = ResponseFormat.model_validate(JSON_SCHEMA_FORMAT)
    assert fmt.to_openai() == {
        "type": "json_schema",
        "json_schema": {"name": "answer", "schema": SCHEMA, "strict": True},
    }
    assert ResponseFormat(type="json_object").to_openai() == {"type": "json_object"}
    assert ResponseFormat().to_openai() is None


def test_llm_request_accepts_new_fields_and_structured_prompt_variables():
    request = LLMRequest.model_validate({
        "messages": [{"role": "user", "content": "справка"}],
        "provider": "local_rag",
        "disable_thinking": True,
        "response_format": JSON_SCHEMA_FORMAT,
        "prompt_variables": {"cards": [{"id": "hr_2ndfl"}], "kb": []},
    })
    assert request.provider == LLMProvider.LOCAL_RAG
    assert request.disable_thinking is True
    assert request.response_format.type == ResponseFormatType.JSON_SCHEMA
    assert request.prompt_variables["cards"][0]["id"] == "hr_2ndfl"


def test_render_prompt_iterates_over_structured_variables():
    rendered = render_prompt(
        "{% for c in cards %}{{ c.id }};{% endfor %}",
        {"cards": [{"id": "a"}, {"id": "b"}]},
    )
    assert rendered == "a;b;"


@pytest.mark.asyncio
async def test_router_passes_generation_options_to_gateway(llm_router, mock_gateways):
    request = LLMRequest(
        messages=user(),
        provider=LLMProvider.GEMINI,
        disable_thinking=True,
        response_format=JSON_SCHEMA_FORMAT,
    )
    await llm_router.route(request)
    kwargs = mock_gateways[LLMProvider.GEMINI].complete.call_args.kwargs
    assert kwargs["disable_thinking"] is True
    assert kwargs["response_format"].type == ResponseFormatType.JSON_SCHEMA


@pytest.mark.asyncio
async def test_router_omits_generation_options_when_not_set(llm_router, mock_gateways):
    await llm_router.route(LLMRequest(messages=user(), provider=LLMProvider.OPENAI))
    kwargs = mock_gateways[LLMProvider.OPENAI].complete.call_args.kwargs
    assert "disable_thinking" not in kwargs
    assert "response_format" not in kwargs


@pytest.mark.asyncio
async def test_router_stream_passes_generation_options():
    received = {}
    gateway = make_mock_gateway(LLMProvider.LOCAL_RAG)

    async def stream(*args, **kwargs):
        received.update(kwargs)
        yield StreamResult(content="ok")

    gateway.stream = stream
    router = LLMRouter({LLMProvider.LOCAL_RAG: gateway})
    request = LLMRequest(messages=user(), provider=LLMProvider.LOCAL_RAG, disable_thinking=True)
    chunks = [c async for c in router.stream_route(request)]
    assert chunks[-1].finished is True
    assert received["disable_thinking"] is True


@pytest.mark.asyncio
async def test_auto_tries_local_rag_first_and_fails_over(mock_gateways):
    local = make_mock_gateway(LLMProvider.LOCAL_RAG)
    gateways = {**mock_gateways, LLMProvider.LOCAL_RAG: local}
    router = LLMRouter(gateways, auto_preferred=[LLMProvider.LOCAL_RAG])

    response = await router.route(LLMRequest(messages=user()))
    assert response.provider == LLMProvider.LOCAL_RAG

    local.complete.side_effect = GatewayUnavailableError("ПК выключен")
    response = await router.route(LLMRequest(messages=user()))
    assert response.provider == LLMProvider.GEMINI


@pytest.mark.asyncio
async def test_explicit_local_rag_never_falls_back_to_external(mock_gateways):
    local = make_mock_gateway(LLMProvider.LOCAL_RAG)
    local.complete.side_effect = GatewayUnavailableError("ПК выключен")
    router = LLMRouter({**mock_gateways, LLMProvider.LOCAL_RAG: local},
                       auto_preferred=[LLMProvider.LOCAL_RAG])

    with pytest.raises(GatewayUnavailableError):
        await router.route(LLMRequest(messages=user(), provider=LLMProvider.LOCAL_RAG))
    for provider in (LLMProvider.GEMINI, LLMProvider.OPENAI, LLMProvider.ANTHROPIC):
        mock_gateways[provider].complete.assert_not_called()


@pytest.mark.asyncio
async def test_auto_without_preference_keeps_original_order(mock_gateways):
    local = make_mock_gateway(LLMProvider.LOCAL_RAG)
    router = LLMRouter({**mock_gateways, LLMProvider.LOCAL_RAG: local})
    response = await router.route(LLMRequest(messages=user()))
    assert response.provider == LLMProvider.GEMINI
    local.complete.assert_not_called()


@pytest.fixture
def local_rag_settings(monkeypatch):
    from app.dependencies import get_llm_router

    rag = settings.LOCAL_RAG
    monkeypatch.setattr(rag, "BASE_URL", "http://pc.example:11434/v1/")
    monkeypatch.setattr(rag, "DEFAULT_MODEL", "qwen3:4b-instruct-2507-q4_K_M")
    monkeypatch.setattr(rag, "CONNECT_TIMEOUT_SECONDS", 2.5)
    monkeypatch.setattr(rag, "TIMEOUT_SECONDS", 20)
    monkeypatch.setattr(rag, "MAX_ATTEMPTS", 1)
    monkeypatch.setattr(rag, "THINKING_CONTROL", ThinkingControl.REASONING_EFFORT)
    get_llm_router.cache_clear()
    yield rag
    get_llm_router.cache_clear()


def test_dependencies_register_local_rag_slot(local_rag_settings, monkeypatch):
    from app.dependencies import get_llm_router

    monkeypatch.setattr(local_rag_settings, "IN_AUTO", False)
    router = get_llm_router()
    gateway = router.get_gateway(LLMProvider.LOCAL_RAG)

    assert isinstance(gateway, LocalLLMGateway)
    assert gateway.provider == LLMProvider.LOCAL_RAG
    assert gateway.base_url == "http://pc.example:11434/v1"
    assert gateway.default_model == "qwen3:4b-instruct-2507-q4_K_M"
    assert gateway.connect_timeout == 2.5
    assert gateway.timeout == 20
    assert gateway.max_attempts == 1
    assert gateway.thinking_control == ThinkingControl.REASONING_EFFORT
    assert gateway.use_proxy is False
    auto_order = router._get_order(LLMRequest(messages=user()))
    assert auto_order[0] != LLMProvider.LOCAL_RAG


def test_dependencies_put_local_rag_first_in_auto_when_enabled(local_rag_settings, monkeypatch):
    from app.dependencies import get_llm_router

    monkeypatch.setattr(local_rag_settings, "IN_AUTO", True)
    router = get_llm_router()
    assert router._get_order(LLMRequest(messages=user()))[0] == LLMProvider.LOCAL_RAG


@pytest_asyncio.fixture
async def fake_ollama():
    # поднимаем на случайном порту, как отвечать - задаётся через state["mode"]
    state = {"requests": [], "headers": [], "mode": "ok"}

    async def chat(request: web.Request) -> web.Response:
        state["requests"].append(await request.json())
        state["headers"].append(dict(request.headers))
        if state["mode"] == "error500":
            return web.json_response({"error": "boom"}, status=500)
        if state["mode"] == "slow":
            await asyncio.sleep(2)
        return web.json_response({
            "choices": [{
                "message": {"role": "assistant", "content": '{"service_id": "hr_2ndfl"}'},
                "finish_reason": "stop",
            }],
            "usage": {"prompt_tokens": 12, "completion_tokens": 7, "total_tokens": 19},
        })

    async def embeddings(request: web.Request) -> web.Response:
        body = await request.json()
        state["embed_requests"].append(body)
        if state["mode"] == "error500":
            return web.json_response({"error": "model not found"}, status=500)
        # векторы не нормированы и пришли в обратном порядке - шлюз сортирует и нормирует сам
        data = [
            {"object": "embedding", "index": i, "embedding": fake_vector(text)}
            for i, text in enumerate(body["input"])
        ]
        return web.json_response({
            "object": "list",
            "data": list(reversed(data)),
            "model": body["model"],
            "usage": {"prompt_tokens": 5, "total_tokens": 5},
        })

    state["embed_requests"] = []
    app = web.Application()
    app.router.add_post("/v1/chat/completions", chat)
    app.router.add_post("/v1/embeddings", embeddings)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    state["base_url"] = f"http://127.0.0.1:{port}/v1"
    try:
        yield state
    finally:
        await runner.cleanup()


def fake_vector(text: str) -> list:
    return [float(len(text)), 3.0, 4.0]


def unit(vector: list) -> list:
    norm = sum(x * x for x in vector) ** 0.5
    return [x / norm for x in vector]


def make_local(base_url: str, **kwargs) -> LocalLLMGateway:
    params = dict(
        api_key="",
        base_url=base_url,
        default_model="qwen3:4b-instruct-2507-q4_K_M",
        timeout=5,
        connect_timeout=1,
        provider=LLMProvider.LOCAL_RAG,
        thinking_control=ThinkingControl.REASONING_EFFORT,
        max_attempts=1,
    )
    params.update(kwargs)
    return LocalLLMGateway(**params)


@pytest.mark.asyncio
async def test_local_gateway_sends_ollama_fields(fake_ollama):
    gateway = make_local(fake_ollama["base_url"], api_key="proxy-key")
    try:
        content, usage, model = await gateway.complete(
            user("нужна справка 2-ндфл"),
            temperature=0.1,
            max_tokens=300,
            disable_thinking=True,
            response_format=ResponseFormat.model_validate(JSON_SCHEMA_FORMAT),
        )
    finally:
        await gateway.close()

    body = fake_ollama["requests"][0]
    assert body["model"] == "qwen3:4b-instruct-2507-q4_K_M"
    assert body["reasoning_effort"] == "none"
    assert "chat_template_kwargs" not in body
    assert body["response_format"]["type"] == "json_schema"
    assert body["response_format"]["json_schema"]["schema"] == SCHEMA
    assert body["max_tokens"] == 300
    assert fake_ollama["headers"][0]["Authorization"] == "Bearer proxy-key"
    assert json.loads(content) == {"service_id": "hr_2ndfl"}
    assert usage.total_tokens == 19
    assert model == "qwen3:4b-instruct-2507-q4_K_M"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("control", "disable", "expected_keys", "absent_keys"),
    [
        (ThinkingControl.CHAT_TEMPLATE_KWARGS, True, {"chat_template_kwargs"}, {"reasoning_effort"}),
        (ThinkingControl.NONE, True, set(), {"chat_template_kwargs", "reasoning_effort"}),
        (ThinkingControl.REASONING_EFFORT, False, set(), {"chat_template_kwargs", "reasoning_effort"}),
    ],
)
async def test_local_gateway_thinking_control(fake_ollama, control, disable, expected_keys, absent_keys):
    gateway = make_local(fake_ollama["base_url"], thinking_control=control)
    try:
        await gateway.complete(user(), disable_thinking=disable)
    finally:
        await gateway.close()
    body = fake_ollama["requests"][0]
    assert expected_keys <= body.keys()
    assert not (absent_keys & body.keys())
    assert "response_format" not in body
    assert "Authorization" not in fake_ollama["headers"][0]


@pytest.mark.asyncio
async def test_local_gateway_max_attempts_one_means_single_request(fake_ollama):
    fake_ollama["mode"] = "error500"
    gateway = make_local(fake_ollama["base_url"], max_attempts=1)
    try:
        with pytest.raises(GatewayError) as exc:
            await gateway.complete(user())
    finally:
        await gateway.close()
    assert exc.value.status_code == 500
    assert len(fake_ollama["requests"]) == 1


@pytest.mark.asyncio
async def test_local_gateway_read_timeout_is_gateway_timeout(fake_ollama):
    fake_ollama["mode"] = "slow"
    gateway = make_local(fake_ollama["base_url"], timeout=1)
    try:
        with pytest.raises(GatewayTimeoutError):
            await gateway.complete(user())
    finally:
        await gateway.close()


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.mark.asyncio
async def test_local_gateway_down_fails_fast_with_unavailable_error():
    gateway = make_local(f"http://127.0.0.1:{_free_port()}/v1", connect_timeout=3, max_attempts=3)
    started = time.monotonic()
    try:
        with pytest.raises(GatewayUnavailableError):
            await gateway.complete(user())
    finally:
        await gateway.close()
    # повторов быть не должно, иначе ждали бы дольше
    assert time.monotonic() - started < 4.5


@pytest.mark.asyncio
async def test_local_gateway_connect_timeout_is_unavailable(monkeypatch):
    gateway = make_local("http://pc.example:11434/v1", max_attempts=3)
    calls = 0

    class Session:
        def post(self, *args, **kwargs):
            nonlocal calls
            calls += 1
            raise aiohttp.ConnectionTimeoutError("connect timeout")

    async def get_session():
        return Session()

    monkeypatch.setattr(gateway, "get_session", get_session)
    with pytest.raises(GatewayUnavailableError):
        await gateway.complete(user())
    assert calls == 1


@pytest.mark.asyncio
async def test_unavailable_local_rag_in_auto_switches_quickly(mock_gateways):
    local = make_local(f"http://127.0.0.1:{_free_port()}/v1", connect_timeout=2)
    router = LLMRouter({**mock_gateways, LLMProvider.LOCAL_RAG: local},
                       auto_preferred=[LLMProvider.LOCAL_RAG])
    started = time.monotonic()
    try:
        response = await router.route(LLMRequest(messages=user()))
    finally:
        await local.close()
    assert response.provider == LLMProvider.GEMINI
    assert time.monotonic() - started < 3.5


def make_gemini() -> GeminiGateway:
    return GeminiGateway(
        api_key="test",
        base_url="https://generativelanguage.googleapis.com/v1beta",
        default_model="gemini-2.5-flash",
    )


def test_gemini_payload_json_schema():
    payload = make_gemini()._build_payload(
        user(), 0.1, 300,
        response_format=ResponseFormat.model_validate(JSON_SCHEMA_FORMAT),
    )
    config = payload["generationConfig"]
    assert config["responseMimeType"] == "application/json"
    assert config["responseJsonSchema"] == SCHEMA


def test_gemini_payload_json_object_and_text():
    gateway = make_gemini()
    config = gateway._build_payload(user(), 0.1, None, response_format=ResponseFormat(type="json_object"))["generationConfig"]
    assert config["responseMimeType"] == "application/json"
    assert "responseJsonSchema" not in config
    config = gateway._build_payload(user(), 0.1, None, response_format=ResponseFormat())["generationConfig"]
    assert "responseMimeType" not in config


@pytest.mark.parametrize(
    ("model", "disable", "expected"),
    [
        ("gemini-2.5-flash", True, 0),
        ("gemini-2.5-pro", True, None),
        ("gemini-2.5-flash", False, None),
    ],
)
def test_gemini_thinking_budget(model, disable, expected):
    assert GeminiGateway._resolve_thinking_budget(model, disable) == expected


@pytest.mark.asyncio
async def test_complete_endpoint_passes_response_format(client, llm_router, mock_gateways):
    from main import app
    from app.dependencies import get_llm_router, verify_api_key
    from app.db.database import get_db_write

    async def no_db_session():
        yield None

    app.dependency_overrides[get_llm_router] = lambda: llm_router
    app.dependency_overrides[verify_api_key] = lambda: "test-key"
    app.dependency_overrides[get_db_write] = no_db_session

    response = await client.post(
        "/api/complete",
        headers={"X-API-Key": "test-key"},
        json={
            "messages": [{"role": "user", "content": "справка 2-ндфл"}],
            "provider": "gemini",
            "disable_thinking": True,
            "response_format": JSON_SCHEMA_FORMAT,
        },
    )
    assert response.status_code == 200
    kwargs = mock_gateways[LLMProvider.GEMINI].complete.call_args.kwargs
    assert kwargs["disable_thinking"] is True
    assert kwargs["response_format"].json_schema.schema_ == SCHEMA

    bad = await client.post(
        "/api/complete",
        headers={"X-API-Key": "test-key"},
        json={
            "messages": [{"role": "user", "content": "x"}],
            "response_format": {"type": "json_schema"},
        },
    )
    assert bad.status_code == 422


@pytest.mark.asyncio
async def test_complete_endpoint_maps_unavailable_local_rag_to_502(client, mock_gateways):
    from main import app
    from app.dependencies import get_llm_router, verify_api_key
    from app.db.database import get_db_write

    async def no_db_session():
        yield None

    local = make_mock_gateway(LLMProvider.LOCAL_RAG)
    local.complete.side_effect = GatewayUnavailableError("ПК выключен", provider=LLMProvider.LOCAL_RAG)
    router = LLMRouter({LLMProvider.LOCAL_RAG: local})
    app.dependency_overrides[get_llm_router] = lambda: router
    app.dependency_overrides[verify_api_key] = lambda: "test-key"
    app.dependency_overrides[get_db_write] = no_db_session

    response = await client.post(
        "/api/complete",
        headers={"X-API-Key": "test-key"},
        json={"messages": [{"role": "user", "content": "x"}], "provider": "local_rag"},
    )
    assert response.status_code == 502
    assert "ПК выключен" in response.json()["detail"]


@pytest.mark.asyncio
async def test_local_gateway_embeds_with_prefixes_in_order_and_unit_length(fake_ollama):
    gateway = make_local(
        fake_ollama["base_url"],
        embed_model="multilingual-e5-small",
        embed_query_prefix="query: ",
        embed_document_prefix="passage: ",
    )
    try:
        vectors, usage, model = await gateway.embed(["нужна справка", "отпуск"], input_type="query")
        documents, _, _ = await gateway.embed(["Справка 2-НДФЛ"])
    finally:
        await gateway.close()

    sent = fake_ollama["embed_requests"]
    assert sent[0] == {
        "model": "multilingual-e5-small",
        "input": ["query: нужна справка", "query: отпуск"],
        "encoding_format": "float",
    }
    assert sent[1]["input"] == ["passage: Справка 2-НДФЛ"]
    assert vectors == [
        pytest.approx(unit(fake_vector("query: нужна справка"))),
        pytest.approx(unit(fake_vector("query: отпуск"))),
    ]
    assert documents == [pytest.approx(unit(fake_vector("passage: Справка 2-НДФЛ")))]
    assert model == "multilingual-e5-small" and usage.prompt_tokens == 5


@pytest.mark.asyncio
async def test_embeddings_can_live_on_a_separate_server(fake_ollama):
    # чат - на выключенной машине, векторы - на отдельном сервере эмбеддингов
    gateway = make_local(
        f"http://127.0.0.1:{_free_port()}/v1", embed_model="bge-m3", embed_base_url=fake_ollama["base_url"]
    )
    try:
        vectors, _, model = await gateway.embed(["вода в кулер"])
    finally:
        await gateway.close()
    assert model == "bge-m3" and len(vectors) == 1


@pytest.mark.asyncio
async def test_embeddings_are_refused_without_model_and_by_external_providers():
    local = make_local("http://pc.example:11434/v1")
    gemini = GeminiGateway(api_key="key", base_url="https://gemini.example", default_model="gemini-2.5-flash")
    with pytest.raises(ProviderNotConfiguredError):
        await local.embed(["x"])
    with pytest.raises(ProviderNotConfiguredError):
        await gemini.embed(["x"])


@pytest.mark.asyncio
async def test_embeddings_endpoint(client, fake_ollama):
    from main import app
    from app.dependencies import get_llm_router, verify_api_key
    from app.services.circuit_breaker import circuit_breaker

    circuit_breaker.reset()
    local = make_local(fake_ollama["base_url"], embed_model="bge-m3")
    gemini = GeminiGateway(api_key="key", base_url="https://gemini.example", default_model="gemini-2.5-flash")
    router = LLMRouter({LLMProvider.LOCAL_RAG: local, LLMProvider.GEMINI: gemini})
    app.dependency_overrides[get_llm_router] = lambda: router
    app.dependency_overrides[verify_api_key] = lambda: "test-key"
    headers = {"X-API-Key": "test-key"}

    async def post(body: dict):
        return await client.post("/api/embeddings", headers=headers, json=body)

    try:
        ok = await post({"input": ["справка 2-ндфл", "отпуск"], "input_type": "query", "source": "portal"})
        assert ok.status_code == 200
        data = ok.json()
        assert data["provider"] == "local_rag" and data["model"] == "bge-m3"
        assert data["dimensions"] == 3 and len(data["embeddings"]) == 2
        assert data["usage"]["prompt_tokens"] == 5

        # ИИ-10: внешний провайдер векторы не считает, auto без явного провайдера не принимается
        assert (await post({"input": ["x"], "provider": "gemini"})).status_code == 400
        assert (await post({"input": ["x"], "provider": "openai"})).status_code == 400
        assert (await post({"input": ["x"], "provider": "auto"})).status_code == 422
        assert (await post({"input": ["  "]})).status_code == 422
        assert (await post({"input": []})).status_code == 422
        assert (await post({"input": ["x"] * 65})).status_code == 422

        # ошибка в ответе (модель не скачана) - 502, но чат local_rag не выключается
        fake_ollama["mode"] = "error500"
        for _ in range(6):
            bad = await post({"input": ["x"]})
            assert bad.status_code == 502 and "model not found" in bad.json()["detail"]
        assert circuit_breaker.allow_request(LLMProvider.LOCAL_RAG)
    finally:
        await local.close()
        await gemini.close()
        circuit_breaker.reset()


@pytest.mark.asyncio
async def test_embeddings_endpoint_when_model_machine_is_off(client):
    from main import app
    from app.dependencies import get_llm_router, verify_api_key
    from app.services.circuit_breaker import circuit_breaker

    circuit_breaker.reset()
    local = make_local(f"http://127.0.0.1:{_free_port()}/v1", embed_model="bge-m3")
    app.dependency_overrides[get_llm_router] = lambda: LLMRouter({LLMProvider.LOCAL_RAG: local})
    app.dependency_overrides[verify_api_key] = lambda: "test-key"
    try:
        response = await client.post("/api/embeddings", headers={"X-API-Key": "test-key"}, json={"input": ["x"]})
        assert response.status_code == 502 and "unavailable" in response.json()["detail"]
        # ПК выключен: отказы считаются, после порога векторы и чат сразу получают отказ
        for _ in range(10):
            response = await client.post(
                "/api/embeddings", headers={"X-API-Key": "test-key"}, json={"input": ["x"]}
            )
        assert response.status_code == 503
        assert not circuit_breaker.allow_request(LLMProvider.LOCAL_RAG)
    finally:
        await local.close()
        circuit_breaker.reset()


def _load_assistant_script():
    spec = importlib.util.spec_from_file_location(
        "portal_assistant", ROOT / "scripts" / "portal_assistant.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_portal_assistant_prompt_renders_with_sample_cards():
    sample = json.loads((ROOT / "prompts" / "sample_cards.json").read_text(encoding="utf-8"))
    template = (ROOT / "prompts" / "portal_assistant.j2").read_text(encoding="utf-8")
    rendered = render_prompt(template, {
        "cards": sample["cards"], "kb": sample["kb"], "auto_fields": sample["auto_fields"],
    })
    for card in sample["cards"]:
        assert f"id: {card['id']}" in rendered
    assert "Не спрашивай ФИО, телефон" in rendered
    assert "kb_demo_vpn_setup" in rendered
    assert "{{" not in rendered and "{%" not in rendered

    no_kb = render_prompt(template, {"cards": sample["cards"][:1], "kb": [], "auto_fields": []})
    assert "(подходящих статей не найдено)" in no_kb
    assert "Не спрашивай" not in no_kb


def test_portal_assistant_schema_and_request_are_valid_for_gateway():
    script = _load_assistant_script()
    sample = json.loads((ROOT / "prompts" / "sample_cards.json").read_text(encoding="utf-8"))
    cards, kb = sample["cards"], sample["kb"]

    schema = script.build_response_schema(cards, kb)
    assert schema["properties"]["service_id"]["enum"] == [c["id"] for c in cards] + ["free_form"]
    assert schema["properties"]["source_id"]["enum"] == ["kb_demo_vpn_setup", "none"]
    assert set(schema["required"]) == set(schema["properties"])

    body = script.build_complete_request(
        "нужна справка", "123e4567-e89b-12d3-a456-426614174000", cards, kb, sample["auto_fields"],
    )
    request = LLMRequest.model_validate(body)
    assert request.provider == LLMProvider.LOCAL_RAG
    assert request.disable_thinking is True
    assert request.response_format.to_openai()["json_schema"]["schema"] == schema

    assert script.check_answer({"intent": "request", "service_id": "hr_2ndfl", "source_id": "none"}, cards, kb) == []
    problems = script.check_answer({"intent": "request", "service_id": "made_up", "source_id": "none"}, cards, kb)
    assert problems and "made_up" in problems[0]
