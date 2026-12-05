"""Связка Помощника с ai-gateway на поддельном шлюзе. БД и сеть не нужны."""

import json

import httpx
import pytest

from portal.domain.rag import AssistCandidate, AssistRequest, KbArticle
from portal.exceptions import GatewayError
from portal.integrations.gateway.client import GatewayClient
from portal.integrations.gateway.prompt import FREE_FORM_ID
from portal.integrations.gateway.rag_client import GatewayRagClient
from portal.search.builders import make_doc
from portal.search.index import SearchIndex
from portal.seed.bot_tree import BOT_TREE
from portal.seed.catalog_structure import CATEGORIES, SERVICES

PROMPT_ID = "1b9d6bcd-bbfd-4b2d-9b5d-ab8dfbbd4bed"
PROFILE = ["fio", "phone", "department", "business_unit"]


def catalog():
    ids = {s["code"]: i for i, s in enumerate(SERVICES, start=1)}
    categories = {c["code"]: c["name"] for c in CATEGORIES}
    docs = [
        make_doc(
            ids[s["code"]], s["name"], 1, s.get("synonyms", []), s.get("keywords", []), s.get("examples", [])
        )
        for s in SERVICES
    ]
    candidates = {
        ids[s["code"]]: AssistCandidate(
            service_id=ids[s["code"]],
            name=s["name"],
            form_fields=s["form"]["fields"],
            category=categories[s["category"]],
            synonyms=s.get("synonyms", []),
            examples=s.get("examples", []),
        )
        for s in SERVICES
        if not s.get("external_url")
    }
    kb, node_id = [], 100
    for node in BOT_TREE:
        for item in [node, *node.get("children", [])]:
            node_id += 1
            if item.get("answer"):
                kb.append(KbArticle(node_id, item["title"], item["answer"], item.get("keywords", [])))
    return ids, SearchIndex(docs), candidates, kb


class FakeGateway:
    def __init__(self, answer_for):
        self.answer_for = answer_for
        self.requests: list[dict] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["X-API-Key"] == "key"
        if request.method == "GET" and request.url.path == "/api/prompts":
            return httpx.Response(
                200, json=[{"id": PROMPT_ID, "name": "portal_assistant", "source": "portal"}]
            )
        body = json.loads(request.content)
        self.requests.append(body)
        answer = self.answer_for(body)
        return httpx.Response(
            200,
            json={
                "content": json.dumps(answer, ensure_ascii=False),
                "provider": "local_rag",
                "model": "fake",
                "latency_ms": 5,
            },
        )


def client_for(answer_for):
    ids, index, candidates, kb = catalog()
    fake = FakeGateway(answer_for)
    gateway = GatewayClient("http://gw", "key", 5, transport=httpx.MockTransport(fake))
    return ids, GatewayRagClient(index, candidates, kb, 0.5, gateway, "local_rag"), fake


def answer(**overrides):
    base = {
        "intent": "request",
        "service_id": FREE_FORM_ID,
        "filled_fields": [],
        "missing_fields": [],
        "question": "",
        "answer": "",
        "source_id": "none",
    }
    return {**base, **overrides}


async def test_request_body_and_service_with_defaults():
    ids, client, fake = client_for(lambda body: answer(service_id=str(ids["hr_ndfl"])))
    result = await client.assist(AssistRequest("справка 2ндфл за 2024 год", [], PROFILE))
    assert result.kind == "service" and result.service_id == ids["hr_ndfl"]
    assert result.fields["year"] == 2024
    body = fake.requests[0]
    assert body["provider"] == "local_rag" and body["prompt_id"] == PROMPT_ID
    assert body["prompt_variables"]["auto_fields"] == ["ФИО", "телефон", "подразделение", "бизнес-единица"]
    cards = body["prompt_variables"]["cards"]
    assert cards[0]["id"] == str(ids["hr_ndfl"]) and cards[0]["title"] == "Справка 2-НДФЛ"
    schema = body["response_format"]["json_schema"]["schema"]
    assert FREE_FORM_ID in schema["properties"]["service_id"]["enum"]
    assert body["messages"][-1] == {"role": "user", "content": "справка 2ндфл за 2024 год"}


async def test_clarify_uses_model_question():
    def reply(body):
        return answer(
            service_id=str(ids["access_is"]),
            filled_fields=[{"name": "Программа или система", "value": "1С:ЗУП"}],
            missing_fields=["Для чего нужен доступ"],
            question="Для чего нужен доступ к 1С:ЗУП?",
        )

    ids, client, _ = client_for(reply)
    result = await client.assist(AssistRequest("нужен доступ к 1с зуп", [], PROFILE))
    assert result.kind == "clarify"
    assert result.fields["system"] == "1С:ЗУП"
    assert result.awaiting_field == "reason"
    assert result.question == "Для чего нужен доступ к 1С:ЗУП?"


async def test_question_answered_from_article():
    def reply(body):
        article = next(a for a in body["prompt_variables"]["kb"] if a["title"] == "Что значат статусы")
        return answer(intent="question", answer="Исполнитель ждёт от вас данные", source_id=article["id"])

    _, client, _ = client_for(reply)
    result = await client.assist(AssistRequest("что значат статусы заявок запрос данных", [], PROFILE))
    assert result.kind == "answer" and result.source["title"] == "Что значат статусы"


async def test_free_form_and_history():
    _, client, fake = client_for(lambda body: answer())
    history = [{"role": "user", "text": "не работает"}, {"role": "bot", "text": "Что именно?"}]
    result = await client.assist(AssistRequest("принтер в цехе мигает", history, PROFILE))
    assert result.kind == "free_form"
    assert [m["role"] for m in fake.requests[0]["messages"]] == ["user", "assistant", "user"]


async def test_service_outside_candidates_is_rejected():
    _, client, _ = client_for(lambda body: answer(service_id="999999"))
    with pytest.raises(GatewayError):
        await client.assist(AssistRequest("справка 2ндфл", [], PROFILE))


async def test_gateway_error_is_raised():
    ids, index, candidates, kb = catalog()

    def handler(request):
        if request.url.path == "/api/prompts":
            return httpx.Response(200, json=[{"id": PROMPT_ID, "name": "portal_assistant"}])
        return httpx.Response(502, json={"detail": "local_rag unavailable"})

    gateway = GatewayClient("http://gw", "key", 5, transport=httpx.MockTransport(handler))
    client = GatewayRagClient(index, candidates, kb, 0.5, gateway, "local_rag")
    with pytest.raises(GatewayError, match="502"):
        await client.assist(AssistRequest("справка 2ндфл", [], PROFILE))
