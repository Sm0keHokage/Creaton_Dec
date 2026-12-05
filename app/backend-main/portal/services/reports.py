"""Метрики пилота (ПТ-7, 8.3) и отчёт по пустым выдачам (ФТ-11)."""

from datetime import date, datetime, time, timedelta

from sqlalchemy import and_, distinct, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from portal.models import BotEvent, Employee, SearchLog, Ticket
from portal.models.base import utcnow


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


async def empty_searches(
    session: AsyncSession, date_from: date | None, date_to: date | None, limit: int = 100
) -> list[dict]:
    start, end = period(date_from, date_to)
    rows = (
        await session.execute(
            select(
                SearchLog.normalized_query,
                func.count().label("count"),
                func.count(distinct(SearchLog.employee_id)).label("employees"),
                func.max(SearchLog.created_at).label("last_at"),
                func.min(SearchLog.query).label("example"),
            )
            .where(SearchLog.is_empty.is_(True), SearchLog.created_at >= start, SearchLog.created_at < end)
            .group_by(SearchLog.normalized_query)
            .order_by(func.count().desc(), func.max(SearchLog.created_at).desc())
            .limit(limit)
        )
    ).all()
    return [
        {
            "query": r.normalized_query,
            "example": r.example,
            "count": r.count,
            "employees": r.employees,
            "last_at": r.last_at,
        }
        for r in rows
    ]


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
    bot_openers = (
        await session.scalar(
            select(func.count(distinct(BotEvent.employee_id))).where(bot_period, BotEvent.type == "open")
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

    return {
        "date_from": start.date(),
        "date_to": (end - timedelta(days=1)).date(),
        "searches": searches,
        "empty_searches": empty,
        "empty_share": share(empty, searches),
        "searches_with_ticket": with_ticket,
        "search_to_ticket_share": share(with_ticket, searches),
        "search_fallbacks": fallback,
        "tickets": tickets_total,
        "tickets_by_source": by_source,
        "free_form_tickets": free_form,
        "free_form_reviewed": free_form_reviewed,
        "free_form_reclassified": reclassified,
        "reclassified_share": share(reclassified, free_form_reviewed),
        "employees_active": employees,
        "bot_openers": bot_openers,
        "bot_open_share": share(bot_openers, employees),
        "bot_events": bot_events,
    }
