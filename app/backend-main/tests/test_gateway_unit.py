"""Связка Помощника с ai-gateway на поддельном шлюзе. БД и сеть не нужны."""

import json

import httpx
import pytest

from portal.domain.rag import AssistCandidate, AssistRequest, KbArticle
from portal.domain.search import Hit
from portal.exceptions import GatewayError
from portal.integrations.gateway.client import GatewayClient
from portal.integrations.gateway.prompt import FREE_FORM_ID
from portal.integrations.gateway.rag_client import GatewayRagClient
from portal.integrations.rag.stub_client import StubRagClient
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
            external=bool(s.get("external_url")),
            is_finance=bool(s.get("is_finance")),
        )
        for s in SERVICES
    }
    kb, node_id = [], 100
    for node in BOT_TREE:
        for item in [node, *node.get("children", [])]:
            node_id += 1
            if item.get("answer"):
                kb.append(KbArticle(node_id, item["title"], item["answer"], item.get("keywords", [])))
    return ids, SearchIndex(docs), candidates, kb


class FakeGateway:
    def __init__(self, answer_for, classifier_for=None):
        self.answer_for = answer_for
        self.classifier_for = classifier_for
        self.requests: list[dict] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["X-API-Key"] == "key"
        if request.method == "GET" and request.url.path == "/api/prompts":
            return httpx.Response(
                200, json=[{"id": PROMPT_ID, "name": "portal_assistant", "source": "portal"}]
            )
        body = json.loads(request.content)
        self.requests.append(body)
        if "prompt_id" not in body:
            # Классификатор: отдельный запрос без промпта, отвечает списком service_id
            answer = {"service_ids": self.classifier_for(body) if self.classifier_for else []}
        else:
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


def client_for(answer_for, order=None, classifier_for=None):
    ids, index, candidates, kb = catalog()
    fake = FakeGateway(answer_for, classifier_for)
    gateway = GatewayClient("http://gw", "key", 5, transport=httpx.MockTransport(fake))
    return ids, GatewayRagClient(index, candidates, kb, 0.5, gateway, "local_rag", order), fake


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


async def test_invalid_answer_retried_once_then_free_form():
    """ИИ-19: услуга не из кандидатов - один повторный запрос, затем свободная форма с текстом сотрудника."""
    ids, client, fake = client_for(lambda body: answer(service_id="999999"))
    result = await client.assist(AssistRequest("справка 2ндфл", [], PROFILE))
    assert result.kind == "free_form" and result.suggested_category_id is not None
    assert len(fake.requests) == 2 and result.meta["fallback"] == "invalid_answer"
    assert "999999" in fake.requests[1]["messages"][-1]["content"]
    assert result.candidates[0]["service_id"] == ids["hr_ndfl"]


async def test_option_outside_list_is_retried():
    """ИИ-19: значение поля не из вариантов - повтор; второй ответ проходит проверку."""

    def reply(body):
        level = "Полный доступ" if len(fake.requests) == 1 else "Чтение и запись"
        return answer(
            service_id=str(ids["access_folder"]),
            filled_fields=[
                {"name": "Права", "value": level},
                {"name": "Путь к папке", "value": "\\\\srv\\docs"},
            ],
        )

    ids, client, fake = client_for(reply)
    result = await client.assist(AssistRequest("нужен доступ к папке", [], PROFILE))
    assert len(fake.requests) == 2 and result.meta["attempts"] == 2
    assert result.service_id == ids["access_folder"] and result.fields["level"] == "Чтение и запись"


async def test_cards_carry_fields_defaults_and_history():
    """ИИ-18, ИИ-20: в карточке - поля формы с вариантами и значениями по умолчанию, «Система» из истории."""
    ids, client, fake = client_for(lambda body: answer(service_id=str(ids["access_is"])))
    client.candidates[ids["access_is"]].prefill = {"system": "1С:ЗУП"}
    result = await client.assist(AssistRequest("нужен доступ к программе", [], PROFILE))
    card = next(c for c in fake.requests[0]["prompt_variables"]["cards"] if c["id"] == str(ids["access_is"]))
    fields = {f["name"]: f for f in card["fields"]}
    assert fields["Программа или система"]["default"] == "1С:ЗУП"
    assert fields["Срок доступа"]["options"] == ["Постоянно", "На время"]
    assert fields["Срок доступа"]["default"] == "Постоянно" and "ФИО" not in fields
    assert result.fields["system"] == "1С:ЗУП" and result.awaiting_field == "reason"


async def test_link_card_gives_service_without_fields():
    """ИИ-16: карточка-переход среди кандидатов, ассистент выбирает её - заявка не нужна."""
    ids, client, fake = client_for(lambda body: answer(service_id=str(ids["access_idm"])))
    result = await client.assist(AssistRequest("доступ через портал idm", [], PROFILE))
    card = next(c for c in fake.requests[0]["prompt_variables"]["cards"] if c["id"] == str(ids["access_idm"]))
    assert card["link"] is True and card["fields"] == []
    assert result.kind == "service" and result.service_id == ids["access_idm"] and not result.fields


async def test_llm_classifier_when_lexical_search_is_empty():
    """ИИ-2/ИИ-3: длинное письмо не даёт лексических хитов - модель выбирает услугу из каталога."""
    long_text = "Прошу срочно анулировать моё подписание в ДО перемещение 13690"
    ids, client, fake = client_for(
        lambda body: answer(service_id=str(ids["fin_doc_correction"])),
        classifier_for=lambda body: [str(ids["fin_doc_correction"])],
    )
    result = await client.assist(AssistRequest(long_text, [], PROFILE))
    assert result.kind in ("service", "clarify") and result.service_id == ids["fin_doc_correction"]
    assert result.meta["classifier"] == "llm"
    classifier_request, assistant_request = fake.requests
    assert "prompt_id" not in classifier_request
    assert classifier_request["response_format"]["json_schema"]["name"] == "portal_service_classification"
    cards = assistant_request["prompt_variables"]["cards"]
    assert [c["id"] for c in cards] == [str(ids["fin_doc_correction"])]


async def test_order_hook_applied_before_model():
    """ИИ-17: порядок и состав карточек для модели задаёт порядок выдачи портала."""

    def reverse(hits: list[Hit], limit: int) -> list[Hit]:
        return list(reversed(hits[:limit]))

    _, plain, plain_fake = client_for(lambda body: answer())
    await plain.assist(AssistRequest("справка 2ндфл", [], PROFILE))
    _, ordered, ordered_fake = client_for(lambda body: answer(), order=reverse)
    await ordered.assist(AssistRequest("справка 2ндфл", [], PROFILE))
    plain_ids = [c["id"] for c in plain_fake.requests[0]["prompt_variables"]["cards"]]
    ordered_ids = [c["id"] for c in ordered_fake.requests[0]["prompt_variables"]["cards"]]
    assert ordered_ids == list(reversed(plain_ids))


async def test_stub_picks_first_card_in_order():
    ids, index, candidates, kb = catalog()

    def finance_last(hits: list[Hit], limit: int) -> list[Hit]:
        return sorted(hits, key=lambda h: candidates[h.service_id].is_finance)[:limit]

    stub = StubRagClient(index, candidates, kb, 0.5, finance_last)
    result = await stub.assist(AssistRequest("акт сверки", [], PROFILE))
    assert result.meta == {"mode": "stub"} and result.candidates
    shown = [c["service_id"] for c in result.candidates]
    assert [candidates[s].is_finance for s in shown] == sorted(candidates[s].is_finance for s in shown)
    first = next(c["service_id"] for c in result.candidates if c["relevance"] >= 0.5)
    assert result.service_id == first


async def test_question_without_article_is_not_found():
    """ИИ-8: на вопрос без статьи ассистент не отвечает своими словами."""
    _, client, _ = client_for(lambda body: answer(intent="question", answer="Думаю, что так"))
    result = await client.assist(AssistRequest("что значат статусы заявок", [], PROFILE))
    assert result.kind == "not_found" and result.answer is None and result.meta["intent"] == "question"


async def test_question_with_service_is_a_request():
    """Просьба в форме вопроса: модель назвала услугу - оформляем заявку, а не «нет ответа в базе»."""
    ids, client, _ = client_for(lambda body: answer(intent="question", service_id=str(ids["broken_printer"])))
    result = await client.assist(AssistRequest("почему не печатает принтер?", [], PROFILE))
    assert result.kind in ("service", "clarify") and result.service_id == ids["broken_printer"]
    assert result.candidates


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


async def test_ambiguous_subject_returns_choice():
    """Если несколько услуг про принтер, ассистент спрашивает вариант, а не уходит в free_form."""
    ids, client, _ = client_for(
        lambda body: answer(
            intent="choose",
            service_id=FREE_FORM_ID,
            options=[
                str(ids["broken_printer"]),
                str(ids["tech_cartridge"]),
                str(ids["tech_printer_connect"]),
            ],
            question="Что именно с принтером?",
        )
    )
    result = await client.assist(AssistRequest("с принтером проблема", [], PROFILE))
    assert result.kind == "choose" and result.question == "Что именно с принтером?"
    assert [item["service_id"] for item in result.candidates] == [
        ids["broken_printer"],
        ids["tech_cartridge"],
        ids["tech_printer_connect"],
    ]
