"""Заявки от поиска и каталога до номера, синхронизация статусов с заглушкой Итилиума. Нужна PostgreSQL."""

import dataclasses
import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import select, update

from portal.config import get_settings
from portal.db import session_factory
from portal.integrations.itilium.provider import set_itilium
from portal.integrations.itilium.stub_client import StubItiliumClient
from portal.models import Attachment, Employee, ItiliumStubTicket, RoleAssignment, SearchLog, Ticket
from portal.services.tickets import apply_changes

pytestmark = pytest.mark.usefixtures("database")

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100
LONG_TEXT = (
    "Коллега быстро заменил картридж и проверил печать на всех принтерах отдела. "
    "Отчёты для бухгалтерии ушли вовремя, никто не остался без печати в день закрытия месяца."
)


def _fill(form: list[dict]) -> dict:
    """Обязательные поля формы, которые сотрудник заполняет сам."""
    values = {}
    for f in form:
        if f["hidden"] or not f["required"] or f["default"] is not None or f["type"] == "file":
            continue
        if f["type"] == "select":
            values[f["name"]] = f["options"][0]
        elif f["type"] == "number":
            values[f["name"]] = f.get("min") or 1
        elif f["type"] == "date":
            values[f["name"]] = (date.today() + timedelta(days=30)).isoformat()
        else:
            values[f["name"]] = "Проверка сквозного сценария"
    return values


async def _service(client, headers, category: str, code: str) -> dict:
    categories = (await client.get("/api/categories", headers=headers)).json()
    category_id = next(c["id"] for c in categories if c["code"] == category)
    page = (await client.get(f"/api/categories/{category_id}/services", headers=headers)).json()
    return next(s for s in page["items"] if s["code"] == code)


async def _cartridge_ticket(client, headers) -> dict:
    service = await _service(client, headers, "tech", "tech_cartridge")
    created = await client.post(
        "/api/tickets",
        json={"service_id": service["id"], "fields": {"printer": "Кабинет 105"}},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    return created.json()["ticket"]


async def _itilium_id(ticket_id: int) -> str:
    async with session_factory()() as session:
        return (await session.get(Ticket, ticket_id)).itilium_id


async def test_kp1_machine_clarification_to_ticket(client, as_user):
    """КП-1: «машина» -> уточнение «Виртуальная машина» -> услуга -> форма -> номер заявки."""
    headers = await as_user("morozov.i")
    found = (await client.get("/api/search", params={"q": "машина"}, headers=headers)).json()
    button = next(c for c in found["clarifications"] if c["label"] == "Виртуальная машина")
    assert button["service_id"]
    clicked = await client.post(
        f"/api/search/{found['search_id']}/click", json={"service_id": button["service_id"]}, headers=headers
    )
    assert clicked.status_code == 200
    detail = (await client.get(f"/api/services/{button['service_id']}", headers=headers)).json()
    assert detail["code"] == "tech_vm"
    created = await client.post(
        "/api/tickets",
        json={"service_id": detail["id"], "fields": _fill(detail["form"]), "search_id": found["search_id"]},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["ticket"]["number"]
    assert body["message"].startswith(f"Заявка № {body['ticket']['number']} создана")
    async with session_factory()() as session:
        log = await session.get(SearchLog, found["search_id"])
        assert log.ended_with_ticket and log.chosen_service_id == detail["id"]


async def test_kp2_catalog_to_ticket(client, as_user):
    """КП-2: главная -> каталог -> категория -> фильтр -> форма услуги -> номер заявки."""
    headers = await as_user("pavlov.r")
    home = (await client.get("/api/home", headers=headers)).json()
    access = next(c for c in home["categories"] if c["code"] == "access")
    filtered = (
        await client.get(f"/api/categories/{access['id']}/services", params={"sla": "1"}, headers=headers)
    ).json()
    assert filtered["total"] > 0 and all(s["sla_days"] <= 1 for s in filtered["items"])
    service = next(s for s in filtered["items"] if not s["external_url"])
    detail = (await client.get(f"/api/services/{service['id']}", headers=headers)).json()
    assert [b["title"] for b in detail["breadcrumbs"]] == ["Каталог", access["name"], detail["name"]]
    created = await client.post(
        "/api/tickets", json={"service_id": detail["id"], "fields": _fill(detail["form"])}, headers=headers
    )
    assert created.status_code == 201, created.text
    body = created.json()
    me = (await client.get("/api/me", headers=headers)).json()
    assert body["message"].startswith(f"Заявка № {body['ticket']['number']} создана")
    assert body["ticket"]["due_at"] and body["ticket"]["stage"]["index"] == 1
    assert body["ticket"]["fields"]["fio"] == me["fio"]
    mine = (await client.get("/api/tickets", headers=headers)).json()
    assert mine["items"][0]["id"] == body["ticket"]["id"]


async def test_sync_job_sets_real_executor(client, as_user):
    """Фоновая синхронизация: заглушка выполняет заявку, исполнитель - сотрудник из оргструктуры."""
    from portal.jobs.scheduler import SYNC_KEY, sync_ticket_statuses
    from portal.redis_client import get_redis

    headers = await as_user("egorova.n")
    ticket = await _cartridge_ticket(client, headers)
    assert ticket["executor_id"] is None
    # Сдвигаем только эту заявку: advance() с будущим временем продвинул бы заявки других тестов
    progress = timedelta(minutes=get_settings().stub_progress_minutes)
    async with session_factory()() as session:
        await session.execute(
            update(ItiliumStubTicket)
            .where(ItiliumStubTicket.id == int(await _itilium_id(ticket["id"])))
            .values(created_at=ItiliumStubTicket.created_at - 3 * progress)
        )
        await session.commit()
    await get_redis().delete(SYNC_KEY)

    assert await sync_ticket_statuses() >= 1

    detail = (await client.get(f"/api/tickets/{ticket['id']}", headers=headers)).json()
    assert detail["status"] == "done"
    assert detail["executor_name"] and detail["executor_id"] is not None
    assert detail["can_thank_executor"] is True
    async with session_factory()() as session:
        executor = await session.get(Employee, detail["executor_id"])
        roles = set(
            await session.scalars(
                select(RoleAssignment.role).where(RoleAssignment.employee_id == executor.id)
            )
        )
    assert executor.fio == detail["executor_name"] and "first_line" in roles
    check = (
        await client.post(
            "/api/thanks/check",
            json={"ticket_id": ticket["id"], "reason": "beyond_duty", "text": LONG_TEXT},
            headers=headers,
        )
    ).json()
    assert check["ok"] is True and check["recipient"]["id"] == detail["executor_id"]
    notes = (await client.get("/api/notifications", headers=headers)).json()["items"]
    assert any(n["type"] == "ticket_status" and n["payload"].get("ticket_id") == ticket["id"] for n in notes)


async def test_executor_bound_when_employee_appears_later(client, as_user):
    headers = await as_user("egorova.n")
    ticket = await _cartridge_ticket(client, headers)
    itilium_id = await _itilium_id(ticket["id"])
    stub = StubItiliumClient()
    await stub.set_status(itilium_id, "in_progress")
    change = await stub.get_ticket(itilium_id)
    # Автор заявки сам себе не исполнитель
    assert change.executor_login and change.executor_login != "egorova.n"
    async with session_factory()() as session:
        # Сначала исполнителя нет в оргструктуре, потом он появляется под тем же именем
        await apply_changes(session, [dataclasses.replace(change, executor_login="nobody.x")])
        await apply_changes(session, [change])
    async with session_factory()() as session:
        row = await session.get(Ticket, ticket["id"])
        executor_login = await session.scalar(select(Employee.ad_login).where(Employee.id == row.executor_id))
    assert row.executor_name == change.executor_name and executor_login == change.executor_login


async def test_free_form_category_not_overwritten_by_sync(client, as_user):
    """Категория, с которой заявку подали, - не разбор 1-й линией; ручная переклассификация не теряется."""
    headers = await as_user("nikitin.a")
    admin = await as_user("sokolov.i")
    categories = {c["code"]: c["id"] for c in (await client.get("/api/categories", headers=headers)).json()}
    stub = StubItiliumClient()

    async def create() -> tuple[dict, str]:
        created = await client.post(
            "/api/tickets/free-form",
            json={"text": "Не открывается программа учёта станков", "category_id": categories["broken"]},
            headers=headers,
        )
        assert created.status_code == 201, created.text
        ticket = created.json()["ticket"]
        return ticket, await _itilium_id(ticket["id"])

    async def final_category(ticket_id: int) -> int | None:
        async with session_factory()() as session:
            return (await session.get(Ticket, ticket_id)).final_category_id

    async def unreviewed() -> set[int]:
        page = (await client.get("/api/admin/free-form-tickets", params={"limit": 200}, headers=admin)).json()
        return {i["ticket"]["id"] for i in page["items"]}

    ticket, itilium_id = await create()
    async with session_factory()() as session:
        await apply_changes(session, [await stub.get_ticket(itilium_id)])
    assert await final_category(ticket["id"]) is None
    assert ticket["id"] in await unreviewed()

    reclassified = await client.post(
        f"/api/admin/tickets/{ticket['id']}/reclassify",
        json={"category_id": categories["systems"]},
        headers=admin,
    )
    assert reclassified.status_code == 200
    await stub.set_status(itilium_id, "in_progress")
    async with session_factory()() as session:
        assert await apply_changes(session, [await stub.get_ticket(itilium_id)]) == 1
    assert await final_category(ticket["id"]) == categories["systems"]
    assert ticket["id"] not in await unreviewed()

    # 1-я линия сменила категорию в самом Итилиуме - это разбор
    other, other_itilium_id = await create()
    async with session_factory()() as session:
        await session.execute(
            update(ItiliumStubTicket)
            .where(ItiliumStubTicket.id == int(other_itilium_id))
            .values(category_code="account")
        )
        await session.commit()
        await apply_changes(session, [await stub.get_ticket(other_itilium_id)])
    assert await final_category(other["id"]) == categories["account"]


async def test_reply_sends_attachments_to_itilium(client, as_user):
    headers = await as_user("volkov.s")
    ticket = await _cartridge_ticket(client, headers)
    itilium_id = await _itilium_id(ticket["id"])
    stub = StubItiliumClient()
    await stub.set_status(itilium_id, "data_request")
    async with session_factory()() as session:
        assert await apply_changes(session, [await stub.get_ticket(itilium_id)]) == 1

    uploaded = await client.post(
        "/api/attachments", files={"file": ("scan.png", PNG, "image/png")}, headers=headers
    )
    assert uploaded.status_code == 201, uploaded.text
    replied = await client.post(
        f"/api/tickets/{ticket['id']}/reply",
        json={"text": "Скан во вложении", "attachment_ids": [uploaded.json()["id"]]},
        headers=headers,
    )
    assert replied.status_code == 200, replied.text
    body = replied.json()
    assert body["status"] == "in_progress"
    assert [a["id"] for a in body["attachments"]] == [uploaded.json()["id"]]
    async with session_factory()() as session:
        sent = (await session.get(ItiliumStubTicket, int(itilium_id))).comments[-1]
    assert sent["text"] == "Скан во вложении"
    assert [(f["filename"], f["content_type"]) for f in sent["attachments"]] == [("scan.png", "image/png")]


class BrokenItilium(StubItiliumClient):
    async def add_comment(self, itilium_id, author_login, text, attachments=None):
        raise RuntimeError("Итилиум недоступен")


async def test_reply_itilium_error_is_502(client, as_user):
    headers = await as_user("volkov.s")
    ticket = await _cartridge_ticket(client, headers)
    uploaded = await client.post(
        "/api/attachments", files={"file": ("scan.png", PNG, "image/png")}, headers=headers
    )
    set_itilium(BrokenItilium())
    try:
        failed = await client.post(
            f"/api/tickets/{ticket['id']}/reply",
            json={"text": "Ответ", "attachment_ids": [uploaded.json()["id"]]},
            headers=headers,
        )
    finally:
        set_itilium(None)
    assert failed.status_code == 502
    async with session_factory()() as session:
        attachment = await session.get(Attachment, uuid.UUID(uploaded.json()["id"]))
        assert attachment.ticket_id is None


async def test_cannot_thank_executor_from_own_department(client, as_user):
    """ФТ-30: исполнитель из департамента автора - флаг совпадает с POST /thanks/check."""
    headers = await as_user("ivanov.p")
    ticket = await _cartridge_ticket(client, headers)
    async with session_factory()() as session:
        colleague = await session.scalar(select(Employee.id).where(Employee.ad_login == "sokolov.i"))
        await session.execute(
            update(Ticket).where(Ticket.id == ticket["id"]).values(status="done", executor_id=colleague)
        )
        await session.commit()
    detail = (await client.get(f"/api/tickets/{ticket['id']}", headers=headers)).json()
    assert detail["can_thank_executor"] is False
    check = await client.post("/api/thanks/check", json={"ticket_id": ticket["id"]}, headers=headers)
    assert check.status_code == 200, check.text
    assert check.json()["ok"] is False


async def test_ticket_rating_after_done(client, as_user):
    """Оценка 1–5 доступна только по выполненной заявке и сохраняется в карточке."""
    headers = await as_user("kuznetsov.d")
    page = (await client.get("/api/tickets", params={"status": "closed"}, headers=headers)).json()
    if not page["items"]:
        pytest.skip("в демо-данных нет закрытых заявок")
    ticket_id = page["items"][0]["id"]
    rated = await client.post(f"/api/tickets/{ticket_id}/rating", json={"rating": 5}, headers=headers)
    assert rated.status_code == 200, rated.text
    assert rated.json()["rating"] == 5
    detail = (await client.get(f"/api/tickets/{ticket_id}", headers=headers)).json()
    assert detail["rating"] == 5
    invalid = await client.post(f"/api/tickets/{ticket_id}/rating", json={"rating": 6}, headers=headers)
    assert invalid.status_code == 422
