"""Итилиум: создание заявок, статусы, исполнитель, комментарии.

Способ интеграции не известен (ОВ-8), поэтому есть интерфейс и две реализации:
- StubItiliumClient - заглушка: хранит заявки в своей таблице и сама двигает их по статусам;
- HttpItiliumClient - место для настоящего API, подключается на этапе 9.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Protocol

from sqlalchemy import select

from portal.config import get_settings
from portal.db import session_factory
from portal.models import ItiliumStubTicket, utcnow

log = logging.getLogger(__name__)


@dataclass
class ItiliumTicketIn:
    service_code: str | None
    service_name: str
    category_code: str | None
    employee_login: str
    employee_fio: str
    business_unit: str
    site: str | None
    sla_days: int
    fields: dict[str, Any] = field(default_factory=dict)
    description: str | None = None
    urgency: str = "normal"
    is_free_form: bool = False
    attachments: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class ItiliumTicket:
    itilium_id: str
    number: str
    status: str
    due_at: datetime | None
    updated_at: datetime
    executor_login: str | None = None
    executor_name: str | None = None
    category_code: str | None = None
    comment: str | None = None


class ItiliumClient(Protocol):
    async def create_ticket(self, data: ItiliumTicketIn) -> ItiliumTicket: ...

    async def get_ticket(self, itilium_id: str) -> ItiliumTicket | None: ...

    async def get_changes(self, since: datetime) -> list[ItiliumTicket]: ...

    async def add_comment(self, itilium_id: str, author_login: str, text: str) -> ItiliumTicket | None: ...


# Порядок, в котором заглушка двигает заявку
STUB_FLOW = ["queued", "assigned", "in_progress", "done"]
STUB_EXECUTORS = [
    ("support.ivanov", "Иванов Пётр (1-я линия)"),
    ("support.smirnova", "Смирнова Анна (2-я линия)"),
    ("support.kuznetsov", "Кузнецов Олег (рабочие места)"),
]
NUMBER_BASE = 2_100_000


def _to_ticket(row: ItiliumStubTicket, comment: str | None = None) -> ItiliumTicket:
    return ItiliumTicket(
        itilium_id=str(row.id),
        number=row.number,
        status=row.status,
        due_at=row.due_at,
        updated_at=row.updated_at,
        executor_login=row.executor_login,
        executor_name=row.executor_name,
        category_code=row.category_code,
        comment=comment,
    )


class StubItiliumClient:
    """Заглушка Итилиума. Работает в своей сессии БД: это «внешняя система»."""

    def __init__(self, progress_minutes: int | None = None):
        self.progress = timedelta(minutes=progress_minutes or get_settings().stub_progress_minutes)

    async def create_ticket(self, data: ItiliumTicketIn) -> ItiliumTicket:
        async with session_factory()() as session:
            now = utcnow()
            row = ItiliumStubTicket(
                number=f"tmp-{uuid.uuid4().hex[:20]}",
                payload={
                    "service_code": data.service_code,
                    "service_name": data.service_name,
                    "employee_login": data.employee_login,
                    "business_unit": data.business_unit,
                    "site": data.site,
                    "fields": data.fields,
                    "description": data.description,
                    "urgency": data.urgency,
                    "is_free_form": data.is_free_form,
                    "attachments": data.attachments,
                    # Бизнес-единица влияет на маршрут заявки, а не на каталог (ФТ-18)
                    "route": f"1-я линия {data.business_unit}" if data.is_free_form else data.business_unit,
                },
                status="queued",
                category_code=data.category_code,
                auto_progress=True,
                due_at=now + timedelta(days=max(data.sla_days, 1)),
                created_at=now,
                updated_at=now,
            )
            session.add(row)
            await session.flush()
            row.number = f"{NUMBER_BASE + row.id:010d}"
            await session.commit()
            return _to_ticket(row)

    async def get_ticket(self, itilium_id: str) -> ItiliumTicket | None:
        async with session_factory()() as session:
            row = await session.get(ItiliumStubTicket, int(itilium_id))
            return _to_ticket(row) if row else None

    async def advance(self, now: datetime | None = None) -> int:
        """Имитация работы исполнителей: заявка проходит этапы по одному за stub_progress_minutes."""
        now = now or utcnow()
        changed = 0
        async with session_factory()() as session:
            rows = (
                await session.scalars(
                    select(ItiliumStubTicket).where(
                        ItiliumStubTicket.auto_progress.is_(True),
                        ItiliumStubTicket.status.in_(STUB_FLOW[:-1]),
                    )
                )
            ).all()
            for row in rows:
                steps = int((now - row.created_at) / self.progress)
                target = STUB_FLOW[min(steps, len(STUB_FLOW) - 1)]
                if STUB_FLOW.index(target) > STUB_FLOW.index(row.status):
                    row.status = target
                    if row.executor_login is None and target != "queued":
                        login, name = STUB_EXECUTORS[row.id % len(STUB_EXECUTORS)]
                        row.executor_login, row.executor_name = login, name
                    row.updated_at = now
                    changed += 1
            await session.commit()
        return changed

    async def get_changes(self, since: datetime) -> list[ItiliumTicket]:
        await self.advance()
        async with session_factory()() as session:
            rows = (
                await session.scalars(
                    select(ItiliumStubTicket)
                    .where(ItiliumStubTicket.updated_at > since)
                    .order_by(ItiliumStubTicket.updated_at)
                )
            ).all()
            return [_to_ticket(r) for r in rows]

    async def add_comment(self, itilium_id: str, author_login: str, text: str) -> ItiliumTicket | None:
        async with session_factory()() as session:
            row = await session.get(ItiliumStubTicket, int(itilium_id))
            if row is None:
                return None
            now = utcnow()
            row.comments = [*row.comments, {"author": author_login, "text": text, "at": now.isoformat()}]
            # Ответ на «Запрос данных» возвращает заявку в работу
            if row.status in ("data_request", "review"):
                row.status = "in_progress"
            row.updated_at = now
            await session.commit()
            return _to_ticket(row, comment=text)

    async def set_status(self, itilium_id: str, status: str, auto_progress: bool = False) -> None:
        """Для демо и тестов: поставить заявке нужный статус (например, «Запрос данных»)."""
        async with session_factory()() as session:
            row = await session.get(ItiliumStubTicket, int(itilium_id))
            if row is None:
                return
            row.status = status
            row.auto_progress = auto_progress
            row.updated_at = utcnow()
            await session.commit()


class HttpItiliumClient:
    """Настоящий клиент Итилиума. Подключается, когда будет известен API (ОВ-8, ПТ-9)."""

    def __init__(self, base_url: str, token: str):
        self.base_url = base_url
        self.token = token

    async def create_ticket(self, data: ItiliumTicketIn) -> ItiliumTicket:
        raise NotImplementedError("API Итилиума не подключён: ITILIUM_MODE=stub")

    async def get_ticket(self, itilium_id: str) -> ItiliumTicket | None:
        raise NotImplementedError("API Итилиума не подключён: ITILIUM_MODE=stub")

    async def get_changes(self, since: datetime) -> list[ItiliumTicket]:
        raise NotImplementedError("API Итилиума не подключён: ITILIUM_MODE=stub")

    async def add_comment(self, itilium_id: str, author_login: str, text: str) -> ItiliumTicket | None:
        raise NotImplementedError("API Итилиума не подключён: ITILIUM_MODE=stub")


_client: ItiliumClient | None = None


def get_itilium() -> ItiliumClient:
    global _client
    if _client is None:
        settings = get_settings()
        if settings.itilium_mode == "http":
            _client = HttpItiliumClient(settings.itilium_url, settings.itilium_token)
        else:
            _client = StubItiliumClient()
    return _client


def set_itilium(client: ItiliumClient | None) -> None:
    global _client
    _client = client
