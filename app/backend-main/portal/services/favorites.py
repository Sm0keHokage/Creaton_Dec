"""«Избранное» (ФТ-19, ФТ-20) и «Частые запросы» (ФТ-21)."""

from dataclasses import dataclass

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from portal.models import Favorite, Service, Ticket
from portal.schemas.catalog import ServiceCard
from portal.services.catalog import favorite_ids, services_by_ids, to_card
from portal.services.profile import CurrentUser
from portal.services.stats import history_counts, popularity_map

FAVORITES_LIMIT = 8
FREQUENT_LIMIT = 5


class FavoriteError(Exception):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


async def list_favorites(session: AsyncSession, user: CurrentUser) -> list[ServiceCard]:
    rows = (
        await session.scalars(
            select(Favorite)
            .where(Favorite.employee_id == user.id)
            .order_by(Favorite.position, Favorite.created_at)
        )
    ).all()
    services = await services_by_ids(session, [r.service_id for r in rows])
    popularity = await popularity_map(session)
    ids = {r.service_id for r in rows}
    return [to_card(services[r.service_id], popularity, ids) for r in rows if r.service_id in services]


async def add_favorite(session: AsyncSession, user: CurrentUser, service_id: int) -> list[ServiceCard]:
    service = await session.get(Service, service_id)
    if service is None or not service.is_active:
        raise FavoriteError(404, "Услуга не найдена")
    existing = await session.get(Favorite, (user.id, service_id))
    if existing is None:
        count = await session.scalar(select(func.count()).where(Favorite.employee_id == user.id)) or 0
        if count >= FAVORITES_LIMIT:
            raise FavoriteError(409, f"В «Избранном» не больше {FAVORITES_LIMIT} услуг")
        position = await session.scalar(
            select(func.coalesce(func.max(Favorite.position), -1)).where(Favorite.employee_id == user.id)
        )
        session.add(Favorite(employee_id=user.id, service_id=service_id, position=int(position) + 1))
        await session.commit()
    return await list_favorites(session, user)


async def remove_favorite(session: AsyncSession, user: CurrentUser, service_id: int) -> list[ServiceCard]:
    await session.execute(
        delete(Favorite).where(Favorite.employee_id == user.id, Favorite.service_id == service_id)
    )
    await session.commit()
    return await list_favorites(session, user)


async def reorder_favorites(
    session: AsyncSession, user: CurrentUser, service_ids: list[int]
) -> list[ServiceCard]:
    rows = (await session.scalars(select(Favorite).where(Favorite.employee_id == user.id))).all()
    current = {r.service_id: r for r in rows}
    if set(service_ids) != set(current) or len(service_ids) != len(current):
        raise FavoriteError(400, "Порядок должен содержать все услуги из «Избранного»")
    for position, service_id in enumerate(service_ids):
        current[service_id].position = position
    await session.commit()
    return await list_favorites(session, user)


@dataclass
class FrequentItem:
    service: ServiceCard
    count: int
    last_ticket_id: int | None


@dataclass
class Frequent:
    basis: (
        str  # history - по заявкам сотрудника, department - популярное в подразделении, company - в компании
    )
    caption: str
    items: list[FrequentItem]


async def frequent(session: AsyncSession, user: CurrentUser) -> Frequent:
    """Услуги, поданные 2+ раза за 6 месяцев, по убыванию, до 5. Без истории - популярное в подразделении,
    затем в компании. Финансовые услуги в «Частых» - только для финансовой функции (ФТ-17)."""
    favorites = await favorite_ids(session, user.id)
    popularity = await popularity_map(session)

    counts = {sid: n for sid, n in (await history_counts(session, user.id)).items() if n >= 2}
    if counts:
        services = await services_by_ids(session, list(counts))
        ordered = sorted(counts, key=lambda sid: (-counts[sid], sid))
        items = []
        for sid in ordered:
            if sid not in services:
                continue
            last = await session.scalar(
                select(Ticket.id)
                .where(Ticket.employee_id == user.id, Ticket.service_id == sid)
                .order_by(Ticket.created_at.desc())
                .limit(1)
            )
            items.append(FrequentItem(to_card(services[sid], popularity, favorites), counts[sid], last))
            if len(items) >= FREQUENT_LIMIT:
                break
        if items:
            return Frequent("history", "Подобрано по вашим заявкам", items)

    def allowed(service: Service) -> bool:
        if service.external_url:
            return False
        return user.is_finance_function or not service.is_finance

    if user.employee.department_id is not None:
        dept_pop = await popularity_map(session, user.employee.department_id)
        if dept_pop:
            services = await services_by_ids(session, list(dept_pop))
            ordered = sorted(
                (s for s in services.values() if allowed(s)), key=lambda s: (-dept_pop[s.id], s.id)
            )
            if ordered:
                return Frequent(
                    "department",
                    "Популярное в вашем подразделении",
                    [
                        FrequentItem(to_card(s, popularity, favorites), 0, None)
                        for s in ordered[:FREQUENT_LIMIT]
                    ],
                )

    services = await services_by_ids(session, list(popularity))
    candidates = [s for s in services.values() if allowed(s)]
    if user.is_finance_function:
        # Финансовой функции - сначала финансовые услуги: роботы, закрытие месяца, ЭДО (ФТ-4)
        candidates.sort(key=lambda s: (not s.is_finance, -popularity.get(s.id, 0.0), s.id))
    else:
        candidates.sort(key=lambda s: (-popularity.get(s.id, 0.0), s.id))
    return Frequent(
        "company",
        "Популярное в компании",
        [FrequentItem(to_card(s, popularity, favorites), 0, None) for s in candidates[:FREQUENT_LIMIT]],
    )
