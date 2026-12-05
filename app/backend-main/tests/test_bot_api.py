"""Помощник: уточняющие вопросы по типу поля, доступность услуг, категория для заявки своими словами,
экспорт для rag-service. Нужна PostgreSQL."""

from datetime import date

import pytest
from prometheus_client import REGISTRY
from sqlalchemy import select

from portal.domain.rag import AssistResult
from portal.domain.search import Hit
from portal.services import bot as bot_service
from portal.services import tickets as ticket_service

pytestmark = pytest.mark.usefixtures("database")

KEY = {"X-Internal-Key": "test-internal"}


async def _service(code: str):
    from portal.db import session_factory
    from portal.models import Service

    async with session_factory()() as session:
        return await session.scalar(select(Service).where(Service.code == code))


async def _node_id(code: str) -> int:
    from portal.db import session_factory
    from portal.models import BotNode

    async with session_factory()() as session:
        return await session.scalar(select(BotNode.id).where(BotNode.code == code))


async def _say(client, headers, text: str, draft: dict | None = None) -> dict:
    body: dict = {"text": text}
    if draft is not None:
        body["draft"] = {
            "service_id": draft["service"]["id"],
            "fields": draft["values"],
            "awaiting_field": draft["awaiting_field"],
        }
    response = await client.post("/api/bot/message", json=body, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _actions(reply: dict) -> list[str]:
    return [b["action"] for b in reply["buttons"]]


def _is_option(button: dict) -> bool:
    # Вариант ответа фронтенд отправляет как текст: у такой кнопки нет action, node_id и url
    return button["action"] is None and button["node_id"] is None and not button["url"]


def _assist_returns(monkeypatch, result: AssistResult) -> None:
    async def fake(session, user, request):
        return result

    monkeypatch.setattr(bot_service, "_assist", fake)


async def _confirm(client, headers, draft: dict):
    response = await client.post(
        "/api/bot/confirm-ticket",
        json={"service_id": draft["service"]["id"], "fields": draft["values"]},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()


async def test_bot_select_field_offers_options(client, as_user):
    """«Пособие на ребёнка» -> варианты справки кнопками -> ответ своими словами -> заявка."""
    headers = await as_user("zaitseva.o")
    ask = await _say(client, headers, "пособие на ребенка")
    assert ask["draft"]["service"]["code"] == "hr_child"
    assert ask["draft"]["awaiting_field"] == "kind"
    assert "confirm" not in _actions(ask)
    assert {"edit", "operator"} <= set(_actions(ask))
    options = [b["label"] for b in ask["buttons"] if _is_option(b)]
    kind = next(f for f in ask["draft"]["fields"] if f["name"] == "kind")
    assert kind["type"] == "select" and kind["required"] is True
    assert options == kind["options"] and len(options) == 3

    wrong = await _say(client, headers, "ххх", ask["draft"])
    assert wrong["draft"]["awaiting_field"] == "kind"
    assert "confirm" not in _actions(wrong)

    done = await _say(client, headers, "до 1,5 лет", wrong["draft"])
    assert "confirm" in _actions(done)
    assert done["draft"]["values"]["kind"] == "Пособие до 1,5 лет"
    assert "создана" in (await _confirm(client, headers, done["draft"]))["messages"][0]["text"]


async def test_bot_dates_step_by_step(client, as_user):
    headers = await as_user("fedorov.v")
    reply = await _say(client, headers, "ухожу в отпуск, нужен заместитель")
    assert reply["draft"]["service"]["code"] == "vac_substitution"
    assert reply["draft"]["awaiting_field"] == "deputy"
    reply = await _say(client, headers, "Громова Татьяна", reply["draft"])
    assert reply["draft"]["awaiting_field"] == "date_from"
    assert "«С»" in reply["messages"][0]["text"]
    reply = await _say(client, headers, "01.03.2027", reply["draft"])
    assert reply["draft"]["awaiting_field"] == "date_to"
    wrong = await _say(client, headers, "абв", reply["draft"])
    assert wrong["draft"]["awaiting_field"] == "date_to"
    assert "confirm" not in _actions(wrong)
    done = await _say(client, headers, "14 марта 2027", wrong["draft"])
    assert "confirm" in _actions(done)
    assert done["draft"]["values"]["date_from"] == "2027-03-01"
    assert done["draft"]["values"]["date_to"] == "2027-03-14"
    await _confirm(client, headers, done["draft"])


async def test_bot_tree_service_asks_required_field(client, as_user):
    headers = await as_user("fedorov.v")
    response = await client.post(
        "/api/bot/message", json={"node_id": await _node_id("hr_vacation")}, headers=headers
    )
    reply = response.json()
    assert reply["draft"]["service"]["code"] == "vac_substitution"
    assert reply["draft"]["awaiting_field"] == "deputy"
    assert "confirm" not in _actions(reply)
    assert reply["messages"][-1]["text"] == "Уточните, пожалуйста: кто замещает"


async def test_bot_checks_values_from_rag_service(client, as_user, monkeypatch):
    """Значения от rag-service проверяются до «Отправить»; плейсхолдеры вычисляются."""
    headers = await as_user("zaitseva.o")
    ndfl = await _service("hr_ndfl")
    _assist_returns(
        monkeypatch,
        AssistResult(kind="service", service_id=ndfl.id, fields={"year": "$last_year", "copies": "2"}),
    )
    reply = await _say(client, headers, "справка о доходах")
    assert "confirm" in _actions(reply)
    assert reply["draft"]["values"]["year"] == date.today().year - 1
    assert reply["draft"]["values"]["copies"] == 2

    child = await _service("hr_child")
    _assist_returns(
        monkeypatch, AssistResult(kind="service", service_id=child.id, fields={"kind": "до 1,5 лет"})
    )
    reply = await _say(client, headers, "пособие до 1,5 лет")
    assert "confirm" not in _actions(reply)
    assert reply["draft"]["awaiting_field"] == "kind"
    assert reply["messages"][0]["text"].startswith("Выберите значение из списка. Уточните, пожалуйста")
    assert any(_is_option(b) for b in reply["buttons"])


async def test_bot_skips_services_of_other_business_unit(client, as_user, monkeypatch):
    nbu = await as_user("belova.o")
    reply = await _say(client, nbu, "робот УУО")
    assert reply["draft"] is None
    assert "confirm" not in _actions(reply) and "free_form" in _actions(reply)

    uh = await _say(client, await as_user("kuznetsov.d"), "робот УУО")
    assert uh["draft"]["service"]["code"] == "fin_robots_uuo"

    # rag-service тоже может предложить такую услугу: портал её не показывает
    uuo = await _service("fin_robots_uuo")
    _assist_returns(monkeypatch, AssistResult(kind="service", service_id=uuo.id))
    reply = await _say(client, nbu, "робот")
    assert reply["draft"] is None and "free_form" in _actions(reply)


async def test_bot_external_service_gives_link(client, as_user, monkeypatch):
    idm = await _service("access_idm")
    _assist_returns(monkeypatch, AssistResult(kind="service", service_id=idm.id))
    reply = await _say(client, await as_user("lebedeva.k"), "доступ к системе")
    assert reply["draft"] is None and "confirm" not in _actions(reply)
    link = next(b for b in reply["buttons"] if b["action"] == "open_portal")
    assert link["url"] == idm.external_url
    assert "внешней системе" in reply["messages"][0]["text"]


async def test_bot_free_form_keeps_assistant_category(client, as_user, monkeypatch):
    headers = await as_user("fedorov.v")
    category_id = (await _service("tech_vm")).category_id
    _assist_returns(monkeypatch, AssistResult(kind="free_form", suggested_category_id=category_id))
    text = "сломался кофейный автомат на третьем этаже"
    reply = await _say(client, headers, text)
    assert reply["suggested_category"]["id"] == category_id
    assert reply["free_form_text"] == text

    history = [{"role": "user", "text": text}]
    created = await client.post(
        "/api/bot/free-form", json={"history": history, "suggested_category_id": category_id}, headers=headers
    )
    assert created.status_code == 200, created.text
    ticket = (await client.get(f"/api/tickets/{created.json()['ticket']['id']}", headers=headers)).json()
    assert ticket["category"]["id"] == category_id

    # Неизвестная категория - не ошибка: категорию подбирает портал
    fallback = await client.post(
        "/api/bot/operator", json={"history": history, "suggested_category_id": 999999}, headers=headers
    )
    assert fallback.status_code == 200, fallback.text


async def test_bot_not_found_offers_close_services(client, as_user, monkeypatch):
    """Нет ответа и нет выбранной услуги - не тупик: до 3 близких услуг кнопками, чужая БЕ скрыта."""
    printer, vm, uuo = (
        await _service("broken_printer"),
        await _service("tech_vm"),
        await _service("fin_robots_uuo"),
    )
    candidates = [{"service_id": s.id, "relevance": 0.6} for s in (uuo, printer, vm)]
    _assist_returns(
        monkeypatch,
        AssistResult(kind="not_found", candidates=candidates, meta={"intent": "question"}),
    )
    reply = await _say(client, await as_user("belova.o"), "почему не проводится документ")
    offered = [b["service_id"] for b in reply["buttons"] if b["service_id"]]
    assert offered == [printer.id, vm.id]
    assert "free_form" in _actions(reply) and "operator" in _actions(reply)
    assert reply["messages"][0]["text"].startswith("В базе знаний нет готового ответа")


async def test_bot_clarify_without_service(client, as_user, monkeypatch):
    _assist_returns(monkeypatch, AssistResult(kind="clarify", question="Автомобиль или виртуальная машина?"))
    reply = await _say(client, await as_user("fedorov.v"), "машина")
    assert reply["messages"][0]["text"] == "Автомобиль или виртуальная машина?"
    assert reply["draft"] is None
    assert {"free_form", "operator"} <= set(_actions(reply))


class FakeRag:
    def __init__(self, hits: list[Hit] | None = None, error: Exception | None = None):
        self.hits = hits or []
        self.error = error

    async def search(self, query: str, limit: int, prefix: bool = False) -> list[Hit]:
        if self.error is not None:
            raise self.error
        return self.hits


def _fallbacks() -> float:
    return REGISTRY.get_sample_value("portal_rag_fallback_total", {"operation": "category"}) or 0


async def test_free_form_category_from_rag_service(client, as_user, monkeypatch):
    headers = await as_user("kuznetsov.d")
    url = "/api/tickets/free-form/category"
    vm = await _service("tech_vm")
    printer = (await client.get(url, params={"text": "не печатает принтер"}, headers=headers)).json()
    assert printer["category"] is not None
    assert printer["category"]["id"] != vm.category_id

    monkeypatch.setattr(ticket_service, "get_http_rag", lambda: FakeRag([Hit(vm.id, 0.9)]))
    found = (await client.get(url, params={"text": "не печатает принтер"}, headers=headers)).json()
    assert found["category"]["id"] == vm.category_id

    before = _fallbacks()
    monkeypatch.setattr(ticket_service, "get_http_rag", lambda: FakeRag(error=TimeoutError()))
    local = (await client.get(url, params={"text": "не печатает принтер"}, headers=headers)).json()
    assert local == printer
    assert _fallbacks() == before + 1


async def test_rag_export_for_assistant(client):
    export = (await client.get("/api/internal/rag/export", headers=KEY)).json()
    ndfl = next(c for c in export["cards"] if c["code"] == "hr_ndfl")
    year = next(f for f in ndfl["required_fields"] if f["name"] == "year")
    assert year["default"] == date.today().year - 1
    defaults = [f["default"] for c in export["cards"] for f in c["required_fields"]]
    assert not any(isinstance(d, str) and d.startswith("$") for d in defaults)
    uuo = next(c for c in export["cards"] if c["code"] == "fin_robots_uuo")
    assert uuo["business_units"] == ["UH"] and uuo["category_id"]
    assert ndfl["business_units"] is None


async def test_cli_assistant_check_in_stub_mode():
    # Команда из README для проверки связки с ai-gateway: в режиме stub отвечает своим разбором
    from portal.cli import assistant_check

    checked = await assistant_check("нужна справка 2-ндфл")
    assert checked["mode"] == "stub"
    ndfl = await _service("hr_ndfl")
    assert checked["result"]["kind"] in {"service", "clarify"}
    assert checked["result"]["service_id"] == ndfl.id


async def _journal(login: str):
    from portal.db import session_factory
    from portal.models import Employee, SearchLog

    async with session_factory()() as session:
        employee_id = await session.scalar(select(Employee.id).where(Employee.ad_login == login))
        return (
            await session.scalars(
                select(SearchLog)
                .where(SearchLog.employee_id == employee_id, SearchLog.source == "bot")
                .order_by(SearchLog.id)
            )
        ).all()


async def test_assistant_journal_and_ticket_link(client, as_user):
    """ИИ-13: запрос к Помощнику - строка журнала с найденными услугами и выбором ассистента,
    ответ на уточняющий вопрос строки не добавляет, заявка из диалога её закрывает."""
    from portal.db import session_factory
    from portal.models import Ticket

    headers = await as_user("gromova.t")
    before = len(await _journal("gromova.t"))
    ask = await _say(client, headers, "пособие на ребенка")
    done = await _say(client, headers, "до 1,5 лет", ask["draft"])
    rows = await _journal("gromova.t")
    assert len(rows) == before + 1
    row, child = rows[-1], await _service("hr_child")
    assert row.query == "пособие на ребенка" and not row.ended_with_ticket
    assert row.details["kind"] == "clarify" and row.details["picked_service_id"] == child.id
    assert row.details["mode"] == "stub" and row.details["latency_ms"] >= 0
    assert row.results[0]["service_id"] == child.id and not row.is_empty

    created = await _confirm(client, headers, done["draft"])
    row = (await _journal("gromova.t"))[-1]
    assert row.ended_with_ticket and row.chosen_service_id == child.id
    async with session_factory()() as session:
        ticket = await session.get(Ticket, created["ticket"]["id"])
        assert ticket.search_log_id == row.id


async def test_assistant_prefills_system_from_history(client, as_user):
    """РК-2, ИИ-20: «Система» из прошлой заявки по этой услуге - в черновике Помощника и в форме."""
    access = await _service("access_is")
    headers = await as_user("belov.k")
    draft = (await _say(client, headers, "нужен доступ к программе"))["draft"]
    assert draft["service"]["id"] == access.id
    fields = {**draft["values"], "system": "1С:ЗУП", "reason": "Расчёт отпусков"}
    await _confirm(client, headers, {**draft, "values": fields})
    again = (await _say(client, headers, "нужен доступ к программе"))["draft"]
    assert again["values"]["system"] == "1С:ЗУП"
    detail = (await client.get(f"/api/services/{access.id}", headers=headers)).json()
    assert next(f for f in detail["form"] if f["name"] == "system")["default"] == "1С:ЗУП"


async def test_eval_assistant_on_testset():
    """ИИ-11, ИИ-12: замер на выборке Итилиум - доля верной услуги в 3 первых и время ответа."""
    from portal.cli import eval_assistant
    from portal.redis_client import close_redis
    from portal.settings import BASE_DIR

    testset = BASE_DIR / "data" / "eval" / "testset.csv"
    try:
        search = await eval_assistant(testset, assist=False, login="kuznetsov.d", out=None)
        assert search["total"] >= 100 and not search["unknown_codes"]
        assert 0 < search["top3_correct"] <= 1 and search["first_correct"] <= search["top3_correct"]
        assert search["latency"]["p95_ms"] >= search["latency"]["p50_ms"] > 0
        assist = await eval_assistant(testset, assist=True, login="kuznetsov.d", out=None)
        assert assist["total"] == search["total"] and sum(assist["kinds"].values()) == assist["total"]
        summary = ("total", "first_correct", "top3_correct", "empty", "latency")
        print("ИИ-12 search:", {k: search[k] for k in summary})
        print("ИИ-12 assist:", {k: assist[k] for k in (*summary, "kinds")})
    finally:
        # Кэш популярности открыл клиент Redis в цикле этого теста
        await close_redis()
