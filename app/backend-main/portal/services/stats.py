"""Популярность услуг и личная история сотрудника."""

import logging
from collections import defaultdict
from datetime import timedelta
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from portal.clock import utcnow
from portal.config import get_settings
from portal.models import Employee, Service, ServiceStats, Ticket
from portal.redis_client import get_redis
from portal.search.ranking import popularity_from_counts

log = logging.getLogger(__name__)

CACHE_TTL = 2 * 24 * 3600
# РК-2, ИИ-20: поля, которые предзаполняются из прошлых заявок сотрудника по той же услуге
HISTORY_FIELDS = ("system", "program")
HISTORY_TICKETS = 200


def _key(department_id: int | None) -> str:
    return "popularity:company" if department_id is None else f"popularity:dept:{department_id}"


async def popularity_map(session: AsyncSession, department_id: int | None = None) -> dict[int, float]:
    try:
        cached = await get_redis().hgetall(_key(department_id))
        if cached:
            return {int(k): float(v) for k, v in cached.items()}
    except Exception as exc:  # noqa: BLE001
        log.debug("redis popularity cache unavailable: %s", exc)
    condition = (
        ServiceStats.department_id.is_(None)
        if department_id is None
        else ServiceStats.department_id == department_id
    )
    rows = (
        await session.execute(select(ServiceStats.service_id, ServiceStats.popularity).where(condition))
    ).all()
    return {service_id: popularity for service_id, popularity in rows}


async def requests_map(session: AsyncSession, department_id: int | None = None) -> dict[int, int]:
    condition = (
        ServiceStats.department_id.is_(None)
        if department_id is None
        else ServiceStats.department_id == department_id
    )
    rows = (
        await session.execute(select(ServiceStats.service_id, ServiceStats.requests_year).where(condition))
    ).all()
    return {service_id: count for service_id, count in rows}


async def recompute_popularity(session: AsyncSession) -> dict[str, int]:
    """Обращения за год = база из выгрузки + заявки портала за 365 дней. Пересчёт раз в сутки."""
    year_ago = utcnow() - timedelta(days=365)
    service_ids = set((await session.scalars(select(Service.id))).all())

    company_rows = {
        row.service_id: row
        for row in (
            await session.scalars(select(ServiceStats).where(ServiceStats.department_id.is_(None)))
        ).all()
    }
    portal_counts = dict(
        (
            await session.execute(
                select(Ticket.service_id, func.count())
                .where(Ticket.service_id.is_not(None), Ticket.created_at >= year_ago)
                .group_by(Ticket.service_id)
            )
        ).all()
    )
    company_counts: dict[int, int] = {}
    for service_id in service_ids:
        row = company_rows.get(service_id)
        if row is None:
            row = ServiceStats(
                service_id=service_id,
                department_id=None,
                imported_requests=0,
                requests_year=0,
                popularity=0.0,
            )
            session.add(row)
            company_rows[service_id] = row
        row.requests_year = row.imported_requests + int(portal_counts.get(service_id, 0))
        company_counts[service_id] = row.requests_year
    company_pop = popularity_from_counts(company_counts)
    for service_id, row in company_rows.items():
        row.popularity = company_pop.get(service_id, 0.0)

    dept_counts: dict[int, dict[int, int]] = defaultdict(dict)
    for department_id, service_id, count in (
        await session.execute(
            select(Employee.department_id, Ticket.service_id, func.count())
            .join(Employee, Employee.id == Ticket.employee_id)
            .where(
                Ticket.service_id.is_not(None),
                Ticket.created_at >= year_ago,
                Employee.department_id.is_not(None),
            )
            .group_by(Employee.department_id, Ticket.service_id)
        )
    ).all():
        dept_counts[department_id][service_id] = int(count)

    await session.execute(delete(ServiceStats).where(ServiceStats.department_id.is_not(None)))
    for department_id, counts in dept_counts.items():
        pops = popularity_from_counts(counts)
        for service_id, count in counts.items():
            session.add(
                ServiceStats(
                    service_id=service_id,
                    department_id=department_id,
                    imported_requests=0,
                    requests_year=count,
                    popularity=pops[service_id],
                )
            )
    await session.commit()

    try:
        redis = get_redis()
        pipe = redis.pipeline()
        old_keys = [k async for k in redis.scan_iter("popularity:dept:*")]
        if old_keys:
            pipe.delete(*old_keys)
        pipe.delete(_key(None))
        if company_pop:
            pipe.hset(_key(None), mapping={str(k): v for k, v in company_pop.items()})
            pipe.expire(_key(None), CACHE_TTL)
        for department_id, counts in dept_counts.items():
            pops = popularity_from_counts(counts)
            pipe.hset(_key(department_id), mapping={str(k): v for k, v in pops.items()})
            pipe.expire(_key(department_id), CACHE_TTL)
        await pipe.execute()
    except Exception as exc:  # noqa: BLE001
        log.warning("popularity cache not updated: %s", exc)
    return {"services": len(company_counts), "departments": len(dept_counts)}


async def history_counts(
    session: AsyncSession, employee_id: int, months: int | None = None
) -> dict[int, int]:
    """Сколько раз сотрудник подавал каждую услугу за последние N месяцев."""
    months = months or get_settings().history_months
    since = utcnow() - timedelta(days=30 * months)
    rows = (
        await session.execute(
            select(Ticket.service_id, func.count())
            .where(
                Ticket.employee_id == employee_id, Ticket.service_id.is_not(None), Ticket.created_at >= since
            )
            .group_by(Ticket.service_id)
        )
    ).all()
    return {service_id: int(count) for service_id, count in rows}


async def history_values(
    session: AsyncSession, employee_id: int, service_ids: list[int] | None = None
) -> dict[int, dict[str, Any]]:
    """РК-2: «Система» и «Программа» из последней заявки сотрудника по каждой услуге за HISTORY_MONTHS.
    Сотрудник видит значение в форме или черновике Помощника и подтверждает или меняет его."""
    since = utcnow() - timedelta(days=30 * get_settings().history_months)
    query = (
        select(Ticket.service_id, Ticket.fields)
        .where(Ticket.employee_id == employee_id, Ticket.service_id.is_not(None), Ticket.created_at >= since)
        .order_by(Ticket.created_at.desc(), Ticket.id.desc())
        .limit(HISTORY_TICKETS)
    )
    if service_ids is not None:
        query = query.where(Ticket.service_id.in_(service_ids))
    values: dict[int, dict[str, Any]] = defaultdict(dict)
    for service_id, fields in (await session.execute(query)).all():
        for name in HISTORY_FIELDS:
            value = (fields or {}).get(name)
            if name not in values[service_id] and isinstance(value, str) and value.strip():
                values[service_id][name] = value.strip()
    return {k: v for k, v in values.items() if v}
