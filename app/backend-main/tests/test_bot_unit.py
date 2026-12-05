"""Модульные тесты Помощника: разбор ответа на уточняющий вопрос, заглушка rag-service и значения
от модели ai-gateway. БД не нужна."""

import json
from datetime import date

import httpx
import pytest

from portal.domain.rag import AssistCandidate, AssistRequest
from portal.integrations.gateway.client import GatewayClient
from portal.integrations.gateway.rag_client import GatewayRagClient
from portal.integrations.rag.parsing import field_question, parse_answer
from portal.integrations.rag.stub_client import StubRagClient
from portal.search.builders import make_doc
from portal.search.index import SearchIndex

TODAY = date(2026, 12, 5)
KIND = {
    "name": "kind",
    "label": "Какая справка",
    "type": "select",
    "required": True,
    "options": [
        "Пособие до 1,5 лет",
        "Единовременное пособие при рождении",
        "Дни по уходу за ребёнком-инвалидом",
    ],
}
MONTHS = {"name": "months", "label": "Период", "type": "select", "options": ["3 месяца", "6 месяцев"]}
VACATION = [
    {"name": "deputy", "label": "Кто замещает", "type": "text", "required": True},
    {"name": "date_from", "label": "С", "type": "date", "required": True},
    {"name": "date_to", "label": "По", "type": "date", "required": True},
]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Пособие до 1,5 лет", "Пособие до 1,5 лет"),
        ("до 1,5 лет", "Пособие до 1,5 лет"),
        ("  ПОСОБИЕ ДО 1,5 ЛЕТ. ", "Пособие до 1,5 лет"),
        ("пособие до 1.5 лет", "Пособие до 1,5 лет"),
        ("единовременное", "Единовременное пособие при рождении"),
        ("по уходу за ребенком", "Дни по уходу за ребёнком-инвалидом"),
    ],
)
def test_select_answer(text, expected):
    assert parse_answer(KIND, text) == expected


def test_select_answer_by_leading_number():
    assert parse_answer(MONTHS, "3") == "3 месяца"
    assert parse_answer(MONTHS, "нужно за 6 месяцев") == "6 месяцев"


@pytest.mark.parametrize("text", ["ххх", "", "пособие"])
def test_select_answer_unknown_or_ambiguous(text):
    with pytest.raises(ValueError):
        parse_answer(KIND, text)


@pytest.mark.parametrize(
    ("text", "expected"),
    [("2", 2), ("два, пожалуйста", 2), ("3 шт", 3), ("1,5", 1.5), ("2025 год", 2025)],
)
def test_number_answer(text, expected):
    assert parse_answer({"name": "n", "type": "number"}, text) == expected


def test_number_answer_wrong():
    with pytest.raises(ValueError, match="число"):
        parse_answer({"name": "n", "type": "number"}, "много")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("01.03.2027", "2027-03-01"),
        ("2027-03-14", "2027-03-14"),
        ("с 15.12.26", "2026-12-15"),
        ("20 декабря", "2026-12-20"),
        ("5 марта 2027", "2027-03-05"),
        ("в отпуске с 1 по 10 марта", "2027-03-10"),
        ("10.01", "2027-01-10"),  # год не назван, дата уже прошла - следующий год
        ("сегодня", "2026-12-05"),
        ("завтра", "2026-12-06"),
        ("послезавтра", "2026-12-07"),
    ],
)
def test_date_answer(text, expected):
    assert parse_answer({"name": "d", "type": "date"}, text, today=TODAY) == expected


@pytest.mark.parametrize("text", ["абв", "31.02.2027", "10 чего-то"])
def test_date_answer_wrong(text):
    with pytest.raises(ValueError, match="дату"):
        parse_answer({"name": "d", "type": "date"}, text, today=TODAY)


def test_checkbox_and_text_answer():
    field = {"name": "c", "type": "checkbox"}
    assert parse_answer(field, "Да") is True
    assert parse_answer(field, "нет, не нужно") is False
    with pytest.raises(ValueError):
        parse_answer(field, "может быть")
    assert parse_answer({"name": "t", "type": "text"}, "  Иванов Иван ") == "Иванов Иван"


def test_field_question():
    assert field_question(VACATION[1]) == "Уточните, пожалуйста: поле «С» (дата, например 15.12.2026)"
    assert field_question(VACATION[0]) == "Уточните, пожалуйста: кто замещает"
    assert field_question({"name": "x", "label": "ФИО гостя", "type": "text"}).endswith("ФИО гостя")
    question = field_question(KIND)
    assert question.startswith("Уточните, пожалуйста: какая справка. Варианты: Пособие до 1,5 лет;")


def _stub(fields):
    # Ответ на уточняющий вопрос разбирается без индекса поиска
    return StubRagClient(None, {1: AssistCandidate(1, "Услуга", fields)}, [], 0.5)


def _answer(text, values, awaiting):
    return AssistRequest(
        message=text,
        history=[],
        auto_fields=[],
        draft={"service_id": 1, "fields": values, "awaiting_field": awaiting},
    )


async def test_stub_asks_again_when_answer_does_not_fit():
    stub = _stub([KIND])
    wrong = await stub.assist(_answer("ххх", {}, "kind"))
    assert wrong.kind == "clarify" and wrong.awaiting_field == "kind"
    assert "kind" not in wrong.fields
    assert wrong.question.startswith("Не нашёл такой вариант. Уточните, пожалуйста: какая справка")

    done = await stub.assist(_answer("до 1,5 лет", {}, "kind"))
    assert done.kind == "service" and done.fields == {"kind": "Пособие до 1,5 лет"}


async def test_stub_fills_dates_step_by_step():
    stub = _stub(VACATION)
    step = await stub.assist(_answer("Петров Пётр", {}, "deputy"))
    assert step.awaiting_field == "date_from"
    wrong = await stub.assist(_answer("на следующей неделе", step.fields, "date_from"))
    assert wrong.awaiting_field == "date_from" and wrong.question.startswith("Не понял дату")
    step = await stub.assist(_answer("01.03.2027", step.fields, "date_from"))
    assert step.awaiting_field == "date_to" and step.fields["date_from"] == "2027-03-01"
    done = await stub.assist(_answer("14.03.2027", step.fields, "date_to"))
    assert done.kind == "service"
    assert done.fields == {"deputy": "Петров Пётр", "date_from": "2027-03-01", "date_to": "2027-03-14"}


def _gateway(filled: list[dict], question: str = "") -> GatewayRagClient:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/prompts":
            return httpx.Response(200, json=[{"id": "p1", "name": "portal_assistant"}])
        answer = {
            "intent": "request",
            "service_id": "1",
            "filled_fields": filled,
            "missing_fields": [],
            "question": question,
            "answer": "",
            "source_id": "none",
        }
        return httpx.Response(200, json={"content": json.dumps(answer, ensure_ascii=False)})

    gateway = GatewayClient("http://gw", "key", 5, transport=httpx.MockTransport(handler))
    index = SearchIndex([make_doc(1, "Справка для пособия", 1, ["пособие на ребенка"], [], [])])
    candidates = {1: AssistCandidate(1, "Справка для пособия", [KIND, *VACATION])}
    return GatewayRagClient(index, candidates, [], 0.5, gateway, "local_rag")


async def test_gateway_values_get_field_types():
    """Строки от модели приводятся к типу поля так же, как ответ сотрудника на уточняющий вопрос."""
    client = _gateway(
        [{"name": "Какая справка", "value": "до 1,5 лет"}, {"name": "С", "value": "01.03.2027"}],
        question="Кто вас замещает?",
    )
    result = await client.assist(AssistRequest("пособие на ребенка", [], []))
    assert result.fields == {"kind": "Пособие до 1,5 лет", "date_from": "2027-03-01"}
    assert result.awaiting_field == "deputy" and result.question == "Кто вас замещает?"

    # Не дата: значение отбрасывается, поле спрашивается своим вопросом, а не вопросом модели
    client = _gateway(
        [{"name": "Какая справка", "value": "до 1,5 лет"}, {"name": "С", "value": "когда-нибудь"}],
        question="Кто вас замещает?",
    )
    result = await client.assist(AssistRequest("пособие на ребенка", [], []))
    assert "date_from" not in result.fields and result.awaiting_field == "deputy"
    assert result.question.startswith("Уточните, пожалуйста")

    # ИИ-19: значение не из вариантов - повторный запрос, после второй ошибки - свободная форма
    client = _gateway([{"name": "Какая справка", "value": "ххх"}], question="Кто вас замещает?")
    result = await client.assist(AssistRequest("пособие на ребенка", [], []))
    assert result.kind == "free_form" and result.meta["attempts"] == 2


class _EmptyResult:
    def all(self):
        return []


class _FakeSession:
    async def scalars(self, *args, **kwargs):
        return _EmptyResult()


async def test_smalltalk_does_not_search_catalog():
    """«Привет» и «спасибо» - короткие реплики, а не запрос каталога."""
    from types import SimpleNamespace

    from portal.services.bot import smalltalk

    user = SimpleNamespace(employee=SimpleNamespace(fio="Иванова Алина"))
    greeting = await smalltalk(_FakeSession(), user, "Привет!")
    assert greeting is not None and "Алина" in greeting.messages[0].text
    thanks = await smalltalk(_FakeSession(), user, "Спасибо")
    assert thanks is not None and "Пожалуйста" in thanks.messages[0].text
    assert await smalltalk(_FakeSession(), user, "привет, не работает принтер") is None
    from portal.services.bot import strip_greeting

    assert strip_greeting("Привет, не работает принтер") == "не работает принтер"
    assert strip_greeting("Добрый день! нужна справка") == "нужна справка"
    assert strip_greeting("привет") == "привет"


def test_dialog_text_skips_menu_and_dedupes():
    from portal.services.bot import dialog_text

    history = [
        {"role": "user", "text": "Мои заявки"},
        {"role": "bot", "text": "Ваши последние заявки"},
        {"role": "user", "text": "Справки"},
        {"role": "user", "text": "привет кто написал Евгения Онегина?"},
        {"role": "user", "text": "кто написал Евгения Онегина?"},
        {"role": "user", "text": "Позвать оператора"},
    ]
    assert dialog_text(history) == "кто написал Евгения Онегина?"


def test_dialog_text_merges_split_question():
    from portal.services.bot import dialog_text

    history = [
        {"role": "user", "text": "не работает"},
        {"role": "user", "text": "принтер в 63 корпусе"},
    ]
    assert dialog_text(history) == "не работает принтер в 63 корпусе"
