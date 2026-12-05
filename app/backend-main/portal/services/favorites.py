"""«Избранное» и «Частые запросы»."""

from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from portal.domain.favorites import Frequent, FrequentItem
from portal.domain.user import CurrentUser
from portal.exceptions import FavoriteError
from portal.models import Employee, Favorite, Service, Ticket
from portal.schemas.catalog import ServiceCard
from portal.services.catalog import FAVORITES_LIMIT, favorite_ids, services_by_ids, to_card, visible_for_bu
from portal.services.stats import history_counts, popularity_map

FREQUENT_LIMIT = 5
FREQUENT_MIN_COUNT = 2


def split_favorites(rows: Sequence[tuple[Any, bool]], limit: int = FAVORITES_LIMIT) -> tuple[list, list]:
    """Строки «Избранного» по порядку и признак «услуга опубликована» -> (видимые, скрытые).
    Снятая с публикации услуга не показывается и не занимает место в лимите; строка остаётся,
    чтобы услуга вернулась в «Избранное», если её снова опубликуют."""
    visible = [row for row, is_active in rows if is_active][:limit]
    shown = {row.service_id for row in visible}
    return visible, [row for row, _ in rows if row.service_id not in shown]


async def _favorite_rows(session: AsyncSession, employee_id: int) -> tuple[list[Favorite], list[Favorite]]:
    rows = (
        await session.execute(
            select(Favorite, Service.is_active)
            .join(Service, Service.id == Favorite.service_id)
            .where(Favorite.employee_id == employee_id)
            .order_by(Favorite.position, Favorite.created_at)
        )
    ).all()
    return split_favorites([(row, is_active) for row, is_active in rows])


async def _lock_favorites(session: AsyncSession, employee_id: int) -> None:
    # Изменения «Избранного» одного сотрудника идут по очереди: двойной клик по звезде
    # не падает на первичном ключе и два параллельных запроса не обходят лимит
    await session.execute(select(Employee.id).where(Employee.id == employee_id).with_for_update())


async def list_favorites(session: AsyncSession, user: CurrentUser) -> list[ServiceCard]:
    visible, _ = await _favorite_rows(session, user.id)
    services = await services_by_ids(session, [r.service_id for r in visible])
    popularity = await popularity_map(session)
    ids = {r.service_id for r in visible}
    return [
        to_card(services[r.service_id], popularity, ids, business_unit=user.employee.business_unit)
        for r in visible
        if r.service_id in services
    ]


async def add_favorite(session: AsyncSession, user: CurrentUser, service_id: int) -> list[ServiceCard]:
    service = await session.get(Service, service_id)
    if service is None or not service.is_active:
        raise FavoriteError(404, "Услуга не найдена")
    await _lock_favorites(session, user.id)
    visible, hidden = await _favorite_rows(session, user.id)
    if all(r.service_id != service_id for r in visible):
        if len(visible) >= FAVORITES_LIMIT:
            raise FavoriteError(409, f"В «Избранном» не больше {FAVORITES_LIMIT} услуг")
        # Новая услуга встаёт за видимыми, скрытые строки - после неё: снова опубликованная услуга
        # не вытеснит из «Избранного» то, что сотрудник добавил позже
        position = max((r.position for r in visible), default=-1) + 1
        for offset, row in enumerate(hidden, start=1):
            row.position = position + offset
        await session.execute(
            pg_insert(Favorite)
            .values(employee_id=user.id, service_id=service_id, position=position)
            .on_conflict_do_nothing(index_elements=["employee_id", "service_id"])
        )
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
    await _lock_favorites(session, user.id)
    visible, hidden = await _favorite_rows(session, user.id)
    current = {r.service_id: r for r in visible}
    if set(service_ids) != set(current) or len(service_ids) != len(current):
        raise FavoriteError(400, "Порядок должен содержать все услуги из «Избранного»")
    for position, service_id in enumerate(service_ids):
        current[service_id].position = position
    for position, row in enumerate(hidden, start=len(service_ids)):
        row.position = position
    await session.commit()
    return await list_favorites(session, user)


def allowed_in_frequent(service: Any, is_finance_function: bool, business_unit: str) -> bool:
    """Внешние ссылки и услуги чужой бизнес-единицы в «Частые» не попадают, финансовые - только
    финансовой функции (ФТ-17)."""
    if service.external_url or not visible_for_bu(service, business_unit):
        return False
    return is_finance_function or not service.is_finance


def pick_history(
    counts: Mapping[int, int],
    services: Mapping[int, Any],
    is_finance_function: bool,
    business_unit: str,
    limit: int = FREQUENT_LIMIT,
) -> list[int]:
    """Услуги, поданные 2+ раза, по убыванию числа заявок. services - только опубликованные."""
    ids = [
        sid
        for sid, n in counts.items()
        if n >= FREQUENT_MIN_COUNT
        and sid in services
        and allowed_in_frequent(services[sid], is_finance_function, business_unit)
    ]
    ids.sort(key=lambda sid: (-counts[sid], sid))
    return ids[:limit]


def pick_popular(
    department_pop: Mapping[int, float],
    company_pop: Mapping[int, float],
    services: Mapping[int, Any],
    is_finance_function: bool,
    business_unit: str,
    limit: int = FREQUENT_LIMIT,
) -> list[tuple[Any, bool]]:
    """Популярное в подразделении, затем добор популярным в компании (ФТ-21).
    Финансовой функции сначала финансовые услуги. Возвращает (услуга, из подразделения)."""
    candidates: list[tuple[int, float, Any]] = []
    seen: set[int] = set()
    for rank, pop in enumerate((department_pop, company_pop)):
        for sid, value in pop.items():
            service = services.get(sid)
            if sid in seen or service is None:
                continue
            if not allowed_in_frequent(service, is_finance_function, business_unit):
                continue
            seen.add(sid)
            candidates.append((rank, value, service))

    def key(item: tuple[int, float, Any]) -> tuple:
        rank, value, service = item
        order = (rank, -value, service.id)
        return (not service.is_finance, *order) if is_finance_function else order

    candidates.sort(key=key)
    return [(service, rank == 0) for rank, _, service in candidates[:limit]]


def popular_caption(picked: Sequence[tuple[Any, bool]]) -> tuple[str, str]:
    from_department = sum(1 for _, is_department in picked if is_department)
    if not from_department:
        return "company", "Популярное в компании"
    if from_department == len(picked):
        return "department", "Популярное в вашем подразделении"
    return "department", "Популярное в подразделении и компании"


async def frequent(session: AsyncSession, user: CurrentUser) -> Frequent:
    """Услуги, поданные 2+ раза за 6 месяцев, по убыванию, до 5. Без истории - популярное в подразделении
    с добором популярным в компании."""
    favorites = await favorite_ids(session, user.id)
    popularity = await popularity_map(session)
    business_unit = user.employee.business_unit

    def card(service: Service) -> ServiceCard:
        return to_card(service, popularity, favorites, business_unit=business_unit)

    counts = await history_counts(session, user.id)
    repeated = [sid for sid, n in counts.items() if n >= FREQUENT_MIN_COUNT]
    if repeated:
        services = await services_by_ids(session, repeated)
        items = []
        for sid in pick_history(counts, services, user.is_finance_function, business_unit):
            last = await session.scalar(
                select(Ticket)
                .where(Ticket.employee_id == user.id, Ticket.service_id == sid)
                .order_by(Ticket.created_at.desc())
                .limit(1)
            )
            items.append(
                FrequentItem(
                    card(services[sid]),
                    counts[sid],
                    last.id if last else None,
                    last.created_at if last else None,
                )
            )
        if items:
            return Frequent("history", "Подобрано по вашим заявкам", items)

    department_pop: dict[int, float] = {}
    if user.employee.department_id is not None:
        department_pop = await popularity_map(session, user.employee.department_id)
    services = await services_by_ids(session, list(set(department_pop) | set(popularity)))
    picked = pick_popular(department_pop, popularity, services, user.is_finance_function, business_unit)
    basis, caption = popular_caption(picked)
    return Frequent(basis, caption, [FrequentItem(card(s), 0, None) for s, _ in picked])
