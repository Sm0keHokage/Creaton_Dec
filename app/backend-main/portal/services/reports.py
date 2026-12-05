"""Метрики пилота и отчёт по пустым выдачам."""

from datetime import date, datetime, time, timedelta

from sqlalchemy import ColumnElement, Integer, and_, case, distinct, func, or_, select, union
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from portal.clock import utcnow
from portal.config import get_settings
from portal.models import BotEvent, Category, Employee, SearchLog, Service, Ticket

LETTER_PREVIEW_CHARS = 200
# Источники search_log, где сотрудник выбирает услугу: поиск портала и Помощник
CHOICE_SOURCES = ("search", "bot")
QUERY_PREVIEW_CHARS = 300


def period(date_from: date | None, date_to: date | None) -> tuple[datetime, datetime]:
    """Период по датам включительно, по умолчанию - последние 30 дней."""
    end_day = date_to or utcnow().date()
    start_day = date_from or end_day - timedelta(days=29)
    tz = utcnow().tzinfo
    return datetime.combine(start_day, time.min, tz), datetime.combine(
        end_day + timedelta(days=1), time.min, tz
    )


def share(part: int, whole: int) -> float:
    return round(part / whole, 4) if whole else 0.0


def _letter_preview(text: str, source: str) -> str:
    # Письмо в отчёте - только начало: подпись с ФИО и телефоном словарю синонимов не нужна
    return text[:LETTER_PREVIEW_CHARS] if source == "autoreply" else text


async def empty_searches(
    session: AsyncSession,
    date_from: date | None,
    date_to: date | None,
    limit: int = 100,
    source: str = "search",
) -> list[dict]:
    """Пустые выдачи по запросу. По умолчанию - только поиск портала, как в метриках пилота;
    autoreply - письма, для которых автоответ не нашёл услугу; all - всё вместе."""
    start, end = period(date_from, date_to)
    conditions = [SearchLog.is_empty.is_(True), SearchLog.created_at >= start, SearchLog.created_at < end]
    if source != "all":
        conditions.append(SearchLog.source == source)
    rows = (
        await session.execute(
            select(
                SearchLog.source,
                SearchLog.normalized_query,
                func.count().label("count"),
                func.count(distinct(SearchLog.employee_id)).label("employees"),
                func.max(SearchLog.created_at).label("last_at"),
                func.min(SearchLog.query).label("example"),
            )
            .where(*conditions)
            .group_by(SearchLog.source, SearchLog.normalized_query)
            .order_by(func.count().desc(), func.max(SearchLog.created_at).desc())
            .limit(limit)
        )
    ).all()
    return [
        {
            "source": r.source,
            "query": _letter_preview(r.normalized_query, r.source),
            "example": _letter_preview(r.example, r.source),
            "count": r.count,
            "employees": r.employees,
            "last_at": r.last_at,
        }
        for r in rows
    ]


async def search_sessions(session: AsyncSession, in_period: ColumnElement[bool]) -> tuple[int, int]:
    """Поисковые сессии сотрудников и сколько из них завершились заявкой (ТЗ 1.5).

    Сессия - поиски одного сотрудника с паузами не дольше SEARCH_SESSION_MINUTES. Заявка по поиску
    закрывает сессию: следующий поиск начинает новую.
    """
    gap = timedelta(minutes=get_settings().search_session_minutes)
    window = {"partition_by": SearchLog.employee_id, "order_by": (SearchLog.created_at, SearchLog.id)}
    prev_at = func.lag(SearchLog.created_at).over(**window)
    prev_ticket = func.lag(SearchLog.ended_with_ticket).over(**window)
    starts = case(
        (or_(prev_at.is_(None), SearchLog.created_at - prev_at > gap, prev_ticket.is_(True)), 1), else_=0
    )
    marked = (
        select(
            SearchLog.id,
            SearchLog.employee_id,
            SearchLog.created_at,
            SearchLog.ended_with_ticket,
            starts.label("starts"),
        )
        .where(in_period, SearchLog.employee_id.is_not(None))
        .subquery()
    )
    numbered = select(
        marked.c.employee_id,
        marked.c.ended_with_ticket,
        func.sum(marked.c.starts)
        .over(partition_by=marked.c.employee_id, order_by=(marked.c.created_at, marked.c.id))
        .label("session_no"),
    ).subquery()
    sessions = (
        select(func.bool_or(numbered.c.ended_with_ticket).label("with_ticket"))
        .group_by(numbered.c.employee_id, numbered.c.session_no)
        .subquery()
    )
    total, with_ticket = (
        await session.execute(
            select(func.count(), func.count().filter(sessions.c.with_ticket.is_(True))).select_from(sessions)
        )
    ).one()
    return total or 0, with_ticket or 0


async def pilot_metrics(session: AsyncSession, date_from: date | None, date_to: date | None) -> dict:
    start, end = period(date_from, date_to)
    in_period = and_(SearchLog.created_at >= start, SearchLog.created_at < end, SearchLog.source == "search")
    searches = await session.scalar(select(func.count()).where(in_period)) or 0
    empty = await session.scalar(select(func.count()).where(in_period, SearchLog.is_empty.is_(True))) or 0
    with_ticket = (
        await session.scalar(select(func.count()).where(in_period, SearchLog.ended_with_ticket.is_(True)))
        or 0
    )
    fallback = (
        await session.scalar(select(func.count()).where(in_period, SearchLog.used_fallback.is_(True))) or 0
    )
    sessions, sessions_with_ticket = await search_sessions(session, in_period)

    ticket_period = and_(Ticket.created_at >= start, Ticket.created_at < end)
    tickets_total = await session.scalar(select(func.count()).select_from(Ticket).where(ticket_period)) or 0
    by_source = dict(
        (
            await session.execute(
                select(Ticket.source, func.count()).where(ticket_period).group_by(Ticket.source)
            )
        ).all()
    )
    free_form = (
        await session.scalar(
            select(func.count()).select_from(Ticket).where(ticket_period, Ticket.is_free_form.is_(True))
        )
        or 0
    )
    free_form_reviewed = (
        await session.scalar(
            select(func.count())
            .select_from(Ticket)
            .where(ticket_period, Ticket.is_free_form.is_(True), Ticket.final_category_id.is_not(None))
        )
        or 0
    )
    # Переклассифицирована - 1-я линия поставила категорию, отличную от выбранной при подаче
    reclassified = (
        await session.scalar(
            select(func.count())
            .select_from(Ticket)
            .where(
                ticket_period,
                Ticket.is_free_form.is_(True),
                Ticket.final_category_id.is_not(None),
                Ticket.final_category_id.is_distinct_from(Ticket.category_id),
            )
        )
        or 0
    )

    bot_period = and_(BotEvent.created_at >= start, BotEvent.created_at < end)
    # Открыл бота - любое действие в нём. Событие open не считаем: фронтенд зовёт /bot/start при каждой
    # загрузке портала, и тогда «открывшими» оказались бы все, кто просто зашёл
    bot_openers = (
        await session.scalar(
            select(func.count(distinct(BotEvent.employee_id))).where(bot_period, BotEvent.type != "open")
        )
        or 0
    )
    bot_events = dict(
        (
            await session.execute(
                select(BotEvent.type, func.count()).where(bot_period).group_by(BotEvent.type)
            )
        ).all()
    )
    employees = (
        await session.scalar(select(func.count()).select_from(Employee).where(Employee.is_active.is_(True)))
        or 0
    )
    # База 8.3 - пользователи портала за период, а не вся оргструктура: искали, подавали заявки, писали боту
    active = union(
        select(SearchLog.employee_id).where(in_period),
        select(Ticket.employee_id).where(ticket_period),
        select(BotEvent.employee_id).where(bot_period),
    ).subquery()
    portal_users = (
        await session.scalar(
            select(func.count()).select_from(active).where(active.c.employee_id.is_not(None))
        )
        or 0
    )

    return {
        "date_from": start.date(),
        "date_to": (end - timedelta(days=1)).date(),
        "searches": searches,
        "empty_searches": empty,
        "empty_share": share(empty, searches),
        "searches_with_ticket": with_ticket,
        "search_to_ticket_share": share(with_ticket, searches),
        "search_sessions": sessions,
        "sessions_with_ticket": sessions_with_ticket,
        "session_to_ticket_share": share(sessions_with_ticket, sessions),
        "search_fallbacks": fallback,
        "tickets": tickets_total,
        "tickets_by_source": by_source,
        "free_form_tickets": free_form,
        "free_form_reviewed": free_form_reviewed,
        "free_form_reclassified": reclassified,
        "reclassified_share": share(reclassified, free_form_reviewed),
        "employees_active": employees,
        "portal_users": portal_users,
        "bot_openers": bot_openers,
        "bot_open_share": share(bot_openers, portal_users),
        "bot_open_share_all": share(bot_openers, employees),
        "bot_events": bot_events,
    }


async def _employee_corrections(
    session: AsyncSession,
    start: datetime,
    end: datetime,
    service_id: int | None,
    category_id: int | None,
    limit: int,
) -> list[dict]:
    """Запрос закончился заявкой не на ту услугу, которую предложили: поиск - первая в выдаче,
    Помощник - выбранная ассистентом. Свободная форма вместо предложенной услуги - тоже исправление."""
    suggested = case(
        (SearchLog.source == "bot", SearchLog.details["picked_service_id"].astext.cast(Integer)),
        else_=SearchLog.results[0]["service_id"].astext.cast(Integer),
    )
    base = (
        select(
            SearchLog.id,
            SearchLog.source,
            SearchLog.query,
            SearchLog.created_at,
            SearchLog.chosen_service_id,
            suggested.label("suggested_id"),
        )
        .where(
            SearchLog.created_at >= start,
            SearchLog.created_at < end,
            SearchLog.source.in_(CHOICE_SOURCES),
            SearchLog.ended_with_ticket.is_(True),
        )
        .subquery()
    )
    s_from, s_to = aliased(Service), aliased(Service)
    c_from, c_to = aliased(Category), aliased(Category)
    ticket_id = select(func.min(Ticket.id)).where(Ticket.search_log_id == base.c.id).scalar_subquery()
    query = (
        select(
            base,
            s_from.name.label("suggested_name"),
            s_to.name.label("chosen_name"),
            c_from.id.label("from_category_id"),
            c_from.name.label("from_category"),
            c_to.id.label("to_category_id"),
            c_to.name.label("to_category"),
            ticket_id.label("ticket_id"),
        )
        .join(s_from, s_from.id == base.c.suggested_id)
        .join(c_from, c_from.id == s_from.category_id)
        .outerjoin(s_to, s_to.id == base.c.chosen_service_id)
        .outerjoin(c_to, c_to.id == s_to.category_id)
        .where(base.c.chosen_service_id.is_distinct_from(base.c.suggested_id))
        .order_by(base.c.created_at.desc(), base.c.id.desc())
        .limit(limit)
    )
    if service_id is not None:
        query = query.where(or_(base.c.suggested_id == service_id, base.c.chosen_service_id == service_id))
    if category_id is not None:
        query = query.where(or_(c_from.id == category_id, c_to.id == category_id))
    return [
        {
            "kind": "employee",
            "source": r.source,
            "query": r.query[:QUERY_PREVIEW_CHARS],
            "created_at": r.created_at,
            "suggested_service_id": r.suggested_id,
            "suggested_service": r.suggested_name,
            "chosen_service_id": r.chosen_service_id,
            "chosen_service": r.chosen_name,
            "category_from_id": r.from_category_id,
            "category_from": r.from_category,
            "category_to_id": r.to_category_id,
            "category_to": r.to_category,
            "ticket_id": r.ticket_id,
        }
        for r in (await session.execute(query)).all()
    ]


async def _first_line_corrections(
    session: AsyncSession, start: datetime, end: datetime, category_id: int | None, limit: int
) -> list[dict]:
    """1-я линия сменила категорию свободной заявки, выбранную при подаче (как в метриках пилота)."""
    c_from, c_to = aliased(Category), aliased(Category)
    query = (
        select(
            Ticket.id,
            Ticket.source,
            Ticket.query_text,
            Ticket.description,
            Ticket.created_at,
            c_from.id.label("from_id"),
            c_from.name.label("from_name"),
            c_to.id.label("to_id"),
            c_to.name.label("to_name"),
        )
        .outerjoin(c_from, c_from.id == Ticket.category_id)
        .join(c_to, c_to.id == Ticket.final_category_id)
        .where(
            Ticket.created_at >= start,
            Ticket.created_at < end,
            Ticket.is_free_form.is_(True),
            Ticket.final_category_id.is_distinct_from(Ticket.category_id),
        )
        .order_by(Ticket.created_at.desc(), Ticket.id.desc())
        .limit(limit)
    )
    if category_id is not None:
        query = query.where(or_(Ticket.category_id == category_id, Ticket.final_category_id == category_id))
    return [
        {
            "kind": "first_line",
            "source": r.source,
            "query": (r.query_text or r.description or "")[:QUERY_PREVIEW_CHARS],
            "created_at": r.created_at,
            "suggested_service_id": None,
            "suggested_service": None,
            "chosen_service_id": None,
            "chosen_service": None,
            "category_from_id": r.from_id,
            "category_from": r.from_name,
            "category_to_id": r.to_id,
            "category_to": r.to_name,
            "ticket_id": r.id,
        }
        for r in (await session.execute(query)).all()
    ]


async def corrections(
    session: AsyncSession,
    date_from: date | None,
    date_to: date | None,
    service_id: int | None = None,
    category_id: int | None = None,
    limit: int = 200,
) -> list[dict]:
    """ИИ-13, ИИ-22: запросы, где услугу или категорию исправили - сотрудник или 1-я линия.
    По ним владелец услуги раз в месяц пополняет примеры формулировок и синонимы карточки.
    С service_id - только исправления сотрудников: у свободной заявки услуги нет."""
    start, end = period(date_from, date_to)
    rows = await _employee_corrections(session, start, end, service_id, category_id, limit)
    if service_id is None:
        rows += await _first_line_corrections(session, start, end, category_id, limit)
    rows.sort(key=lambda r: r["created_at"], reverse=True)
    return rows[:limit]
