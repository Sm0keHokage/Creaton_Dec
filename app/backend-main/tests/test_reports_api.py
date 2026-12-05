"""Отчёты: пустые выдачи без писем автоответа, поисковые сессии, доля открывших бота. Нужна PostgreSQL."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, select

pytestmark = pytest.mark.usefixtures("database")

KEY = {"X-Internal-Key": "test-internal"}


async def test_empty_searches_without_autoreply_letters(client, as_user):
    letter = "Добрый день! Гравицапа барахлит.\n--\nС уважением, Иванов И.И., тел. 123-45-67"
    reply = (await client.get("/api/autoreply/link", params={"text": letter}, headers=KEY)).json()
    assert reply["service_id"] is None
    long_letter = "Гравицапа опять барахлит. " * 30
    assert (await client.get("/api/autoreply/link", params={"text": long_letter}, headers=KEY)).json()[
        "service_id"
    ] is None
    headers = await as_user("pavlov.r")
    empty = (await client.get("/api/search", params={"q": "гравицапа"}, headers=headers)).json()
    assert empty["is_empty"] is True

    admin = await as_user("sokolov.i")
    report = (await client.get("/api/reports/empty-searches", params={"limit": 1000}, headers=admin)).json()
    assert any(r["query"] == "гравицапа" and r["source"] == "search" for r in report)
    assert all(r["source"] == "search" for r in report)
    assert not any("уважением" in r["example"] for r in report)
    pilot = (await client.get("/api/reports/pilot", headers=admin)).json()
    assert sum(r["count"] for r in report) == pilot["empty_searches"]

    letters = (
        await client.get(
            "/api/reports/empty-searches", params={"source": "autoreply", "limit": 1000}, headers=admin
        )
    ).json()
    assert letters and all(r["source"] == "autoreply" for r in letters)
    assert any(r["example"].startswith("Добрый день! Гравицапа") for r in letters)
    # подпись с ФИО и телефоном в журнал не попадает даже у короткого письма
    assert not any("123-45-67" in r["example"] or "уважением" in r["query"] for r in letters)
    assert all(len(r["example"]) <= 200 and len(r["query"]) <= 200 for r in letters)
    assert any(r["example"].startswith("Гравицапа опять") for r in letters)

    both = (
        await client.get(
            "/api/reports/empty-searches", params={"source": "all", "limit": 1000}, headers=admin
        )
    ).json()
    # bot - запросы к Помощнику, по которым поиск не нашёл ни одной услуги (журнал ИИ-13)
    assert {"search", "autoreply"} <= {r["source"] for r in both} <= {"search", "autoreply", "bot"}
    bad = await client.get("/api/reports/empty-searches", params={"source": "mail"}, headers=admin)
    assert bad.status_code == 422


async def test_pilot_sessions_and_bot_share(client, as_user):
    """Сессии и бот за отдельный период со своими строками: «машина» -> уточнение -> заявка - одна
    сессия, завершённая заявкой; сообщение боту без /bot/start - бот открыт."""
    from portal.db import session_factory
    from portal.models import BotEvent, Employee, SearchLog

    t0 = datetime(2001, 3, 5, 9, 0, tzinfo=UTC)
    async with session_factory()() as session:
        ids = dict(
            (
                await session.execute(
                    select(Employee.ad_login, Employee.id).where(
                        Employee.ad_login.in_(["volkov.s", "egorova.n"])
                    )
                )
            ).all()
        )

        def searched(login: str | None, minutes: int, ticket: bool = False, source: str = "search"):
            return SearchLog(
                employee_id=ids[login] if login else None,
                query="машина",
                normalized_query="машина",
                source=source,
                results=[],
                is_empty=False,
                used_fallback=False,
                ended_with_ticket=ticket,
                created_at=t0 + timedelta(minutes=minutes),
            )

        rows = [
            searched("volkov.s", 0),
            searched("volkov.s", 2, ticket=True),
            # после заявки - новая сессия, после паузы в 2 часа - ещё одна
            searched("volkov.s", 5),
            searched("volkov.s", 125),
            searched("egorova.n", 10, ticket=True),
            searched(None, 11, source="autoreply"),
            # egorova.n только загрузила портал (фронтенд сам зовёт /bot/start) - бота она не открывала
            BotEvent(employee_id=ids["egorova.n"], type="open", payload={}, created_at=t0),
            BotEvent(employee_id=ids["volkov.s"], type="message", payload={}, created_at=t0),
        ]
        session.add_all(rows)
        await session.commit()

    try:
        pilot = (
            await client.get(
                "/api/reports/pilot",
                params={"date_from": "2001-03-01", "date_to": "2001-03-31"},
                headers=await as_user("sokolov.i"),
            )
        ).json()
        assert pilot["searches"] == 5
        assert pilot["searches_with_ticket"] == 2
        assert pilot["search_sessions"] == 4
        assert pilot["sessions_with_ticket"] == 2
        assert pilot["session_to_ticket_share"] == 0.5
        assert pilot["portal_users"] == 2
        assert pilot["bot_openers"] == 1
        assert pilot["bot_open_share"] == 0.5
        assert pilot["bot_open_share_all"] == round(1 / pilot["employees_active"], 4)
    finally:
        async with session_factory()() as session:
            await session.execute(delete(SearchLog).where(SearchLog.id.in_([r.id for r in rows[:-2]])))
            await session.execute(delete(BotEvent).where(BotEvent.id.in_([r.id for r in rows[-2:]])))
            await session.commit()


async def test_kp1_search_session_ends_with_ticket(client, as_user):
    admin = await as_user("sokolov.i")
    before = (await client.get("/api/reports/pilot", headers=admin)).json()
    headers = await as_user("volkov.s")
    machine = (await client.get("/api/search", params={"q": "машина"}, headers=headers)).json()
    assert machine["clarifications"]
    found = (await client.get("/api/search", params={"q": "виртуальная машина"}, headers=headers)).json()
    vm = next(r for r in found["results"] if r["service"]["code"] == "tech_vm")["service"]
    created = await client.post(
        "/api/tickets",
        json={"service_id": vm["id"], "fields": {"params": "Linux, 2 CPU"}, "search_id": found["search_id"]},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    after = (await client.get("/api/reports/pilot", headers=admin)).json()
    assert after["searches"] - before["searches"] == 2
    assert after["searches_with_ticket"] - before["searches_with_ticket"] == 1
    # Оба поиска - одна сессия, и она завершилась заявкой
    assert after["sessions_with_ticket"] - before["sessions_with_ticket"] == 1
    assert after["search_sessions"] - before["search_sessions"] <= 1


async def test_bot_message_without_start_counts_as_open(client, as_user):
    headers = await as_user("pavlov.r")
    reply = await client.post("/api/bot/message", json={"text": "справка 2ндфл"}, headers=headers)
    assert reply.status_code == 200, reply.text
    pilot = (await client.get("/api/reports/pilot", headers=await as_user("sokolov.i"))).json()
    assert 0 < pilot["bot_openers"] <= pilot["portal_users"] <= pilot["employees_active"]
    assert pilot["bot_open_share"] == round(pilot["bot_openers"] / pilot["portal_users"], 4)


async def test_corrections_report(client, as_user):
    """ИИ-13, ИИ-22: услугу исправил сотрудник (поиск или Помощник) или категорию - 1-я линия."""
    from portal.db import session_factory
    from portal.models import Employee, SearchLog, Service, Ticket

    t0 = datetime(2002, 6, 3, 9, 0, tzinfo=UTC)
    async with session_factory()() as session:
        employee_id = await session.scalar(select(Employee.id).where(Employee.ad_login == "volkov.s"))
        services = dict(
            (
                await session.execute(
                    select(Service.code, Service).where(Service.code.in_(["hr_ndfl", "hr_182n", "tech_vm"]))
                )
            ).all()
        )
        ndfl, n182, vm = services["hr_ndfl"], services["hr_182n"], services["tech_vm"]

        def logged(source: str, minutes: int, chosen: int | None, results=(), details=None):
            return SearchLog(
                employee_id=employee_id,
                query=f"запрос {minutes}",
                normalized_query=f"запрос {minutes}",
                source=source,
                results=[{"service_id": sid, "relevance": 0.9} for sid in results],
                chosen_service_id=chosen,
                is_empty=False,
                used_fallback=False,
                ended_with_ticket=True,
                details=details or {},
                created_at=t0 + timedelta(minutes=minutes),
            )

        rows = [
            # выбрал вторую подсказку вместо первой - исправление
            logged("search", 1, n182.id, results=[ndfl.id, n182.id]),
            # выбрал первую - не исправление
            logged("search", 2, ndfl.id, results=[ndfl.id, n182.id]),
            # Помощник предложил услугу, а заявка ушла свободной формой
            logged(
                "bot", 3, None, results=[ndfl.id], details={"kind": "clarify", "picked_service_id": ndfl.id}
            ),
            # Помощник услугу не выбрал - сравнивать не с чем
            logged("bot", 4, vm.id, details={"kind": "free_form", "picked_service_id": None}),
        ]
        ticket = Ticket(
            employee_id=employee_id,
            is_free_form=True,
            query_text="кофейный автомат не работает",
            category_id=ndfl.category_id,
            final_category_id=vm.category_id,
            source="portal",
            created_at=t0 + timedelta(minutes=5),
        )
        session.add_all([*rows, ticket])
        await session.commit()

    try:
        headers = await as_user("ivanov.p")
        period = {"date_from": "2002-06-01", "date_to": "2002-06-30"}
        found = (await client.get("/api/reports/corrections", params=period, headers=headers)).json()
        assert [(r["kind"], r["query"]) for r in found] == [
            ("first_line", "кофейный автомат не работает"),
            ("employee", "запрос 3"),
            ("employee", "запрос 1"),
        ]
        first_line, free_form, second = found
        assert first_line["category_from_id"] == ndfl.category_id
        assert first_line["category_to_id"] == vm.category_id
        assert first_line["ticket_id"] == ticket.id
        assert free_form["source"] == "bot" and free_form["suggested_service_id"] == ndfl.id
        assert free_form["chosen_service_id"] is None
        assert second["suggested_service"] == ndfl.name and second["chosen_service_id"] == n182.id

        by_service = await client.get(
            "/api/reports/corrections", params={**period, "service_id": n182.id}, headers=headers
        )
        assert [r["query"] for r in by_service.json()] == ["запрос 1"]
        by_category = await client.get(
            "/api/reports/corrections", params={**period, "category_id": vm.category_id}, headers=headers
        )
        assert [r["kind"] for r in by_category.json()] == ["first_line"]
        employee = await as_user("volkov.s")
        assert (await client.get("/api/reports/corrections", headers=employee)).status_code == 403
    finally:
        async with session_factory()() as session:
            await session.execute(delete(Ticket).where(Ticket.id == ticket.id))
            await session.execute(delete(SearchLog).where(SearchLog.id.in_([r.id for r in rows])))
            await session.commit()
