import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from portal.clock import utcnow
from portal.config import get_settings
from portal.db import session_factory
from portal.domain.itilium import ItiliumTicket, ItiliumTicketIn
from portal.integrations.itilium.converters import _to_ticket
from portal.models import Employee, ItiliumStubTicket, RoleAssignment

# Порядок, в котором заглушка двигает заявку
STUB_FLOW = ["queued", "assigned", "in_progress", "done"]
# Исполнители заглушки - сотрудники 1-й линии из оргструктуры, иначе у заявки не будет executor_id
STUB_EXECUTOR_ROLE = "first_line"
NUMBER_BASE = 2_100_000


class StubItiliumClient:
    """Заглушка Итилиума. Работает в своей сессии БД: это «внешняя система»."""

    def __init__(self, progress_minutes: int | None = None):
        self.progress = timedelta(minutes=progress_minutes or get_settings().stub_progress_minutes)

    @staticmethod
    async def _assign_executor(session: AsyncSession, row: ItiliumStubTicket) -> None:
        """Исполнитель появляется, когда заявку берут в работу."""
        if row.executor_login is not None or row.status == "queued":
            return
        executors = (
            await session.execute(
                select(Employee.ad_login, Employee.fio)
                .join(RoleAssignment, RoleAssignment.employee_id == Employee.id)
                .where(RoleAssignment.role == STUB_EXECUTOR_ROLE, Employee.is_active.is_(True))
                .order_by(Employee.id)
            )
        ).all()
        author = (row.payload or {}).get("employee_login")
        pool = [e for e in executors if e.ad_login != author] or executors
        if pool:
            row.executor_login, row.executor_name = pool[row.id % len(pool)]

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
                    # Бизнес-единица влияет на маршрут заявки, а не на каталог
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
                    await self._assign_executor(session, row)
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

    async def add_comment(
        self, itilium_id: str, author_login: str, text: str, attachments: list[dict[str, Any]] | None = None
    ) -> ItiliumTicket | None:
        async with session_factory()() as session:
            row = await session.get(ItiliumStubTicket, int(itilium_id))
            if row is None:
                return None
            now = utcnow()
            entry = {
                "author": author_login,
                "text": text,
                "attachments": attachments or [],
                "at": now.isoformat(),
            }
            row.comments = [*row.comments, entry]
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
            await self._assign_executor(session, row)
            row.updated_at = utcnow()
            await session.commit()
