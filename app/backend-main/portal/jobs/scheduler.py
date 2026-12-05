"""Фоновые задачи (APScheduler внутри сервиса): статусы заявок, популярность, оргструктура, индекс поиска."""

import logging
from datetime import datetime, timedelta

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from portal.clock import utcnow
from portal.config import get_settings
from portal.db import session_factory
from portal.integrations.itilium.provider import get_itilium
from portal.integrations.orgsource.provider import get_org_source
from portal.observability.metrics import JOB_RUNS
from portal.redis_client import get_redis, job_lock
from portal.search import holder
from portal.services.org import sync_org
from portal.services.stats import recompute_popularity
from portal.services.tickets import apply_changes

log = logging.getLogger(__name__)

SYNC_KEY = "jobs:ticket_sync:since"


async def _run(name: str, coro_factory, ttl: int = 600) -> None:
    async with job_lock(name, ttl) as acquired:
        if not acquired:
            JOB_RUNS.labels(name, "skipped").inc()
            return
        try:
            result = await coro_factory()
            JOB_RUNS.labels(name, "ok").inc()
            log.info("job %s done: %s", name, result)
        except Exception:  # noqa: BLE001
            JOB_RUNS.labels(name, "error").inc()
            log.exception("job %s failed", name)


async def sync_ticket_statuses() -> int:
    """Раз в N минут забирает изменения из Итилиума. Если Итилиум научится слать события - перейдём на них."""
    now = utcnow()
    since = now - timedelta(days=1)
    try:
        stored = await get_redis().get(SYNC_KEY)
        if stored:
            since = datetime.fromisoformat(stored)
    except Exception:  # noqa: BLE001
        pass
    changes = await get_itilium().get_changes(since)
    async with session_factory()() as session:
        updated = await apply_changes(session, changes)
    newest = max((c.updated_at for c in changes), default=None)
    if newest is not None:
        try:
            await get_redis().set(SYNC_KEY, newest.isoformat())
        except Exception:  # noqa: BLE001
            pass
    return updated


async def cleanup_attachments() -> int:
    """Вложения, не прикреплённые к заявке за upload_orphan_hours, удаляются вместе с файлами."""
    from portal.services.tickets import cleanup_orphan_attachments

    async with session_factory()() as session:
        return await cleanup_orphan_attachments(session)


async def refresh_popularity() -> dict:
    async with session_factory()() as session:
        return await recompute_popularity(session)


async def refresh_org() -> dict:
    async with session_factory()() as session:
        return await sync_org(session, get_org_source())


async def refresh_index() -> str:
    holder.invalidate()
    return "invalidated"


async def close_quarters() -> dict:
    """Раз в сутки: согласованные благодарности прошедших кварталов выдаются, гранулы начисляются.
    Повторный запуск ничего не начисляет второй раз."""
    from portal.services.recognition import release_quarter

    async with session_factory()() as session:
        return await release_quarter(session)


async def coffee_match() -> dict:
    from portal.services.coffee import match

    async with session_factory()() as session:
        return await match(session)


async def coffee_followup() -> dict:
    from portal.services.coffee import ask_met_followup

    async with session_factory()() as session:
        return await ask_met_followup(session)


def build_scheduler() -> AsyncIOScheduler:
    settings = get_settings()
    scheduler = AsyncIOScheduler(timezone="UTC")
    scheduler.add_job(
        _run,
        "interval",
        minutes=settings.status_sync_minutes,
        args=["ticket_sync", sync_ticket_statuses],
        id="ticket_sync",
        max_instances=1,
        coalesce=True,
        next_run_time=utcnow() + timedelta(seconds=20),
    )
    scheduler.add_job(
        _run,
        "interval",
        hours=1,
        args=["attachment_cleanup", cleanup_attachments],
        id="attachment_cleanup",
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        _run,
        "cron",
        hour=settings.popularity_hour,
        args=["popularity", refresh_popularity],
        id="popularity",
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        _run,
        "cron",
        hour=settings.org_sync_hour,
        args=["org_sync", refresh_org],
        id="org_sync",
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        _run,
        "interval",
        minutes=5,
        args=["search_index", refresh_index, 60],
        id="search_index",
        max_instances=1,
        coalesce=True,
    )
    if settings.module_recognition:
        scheduler.add_job(
            _run,
            "cron",
            hour=settings.quarter_close_hour,
            args=["quarter_close", close_quarters],
            id="quarter_close",
            max_instances=1,
            coalesce=True,
        )
    if settings.module_coffee:
        scheduler.add_job(
            _run,
            "cron",
            hour=settings.coffee_match_hour,
            args=["coffee_match", coffee_match],
            id="coffee_match",
            max_instances=1,
            coalesce=True,
        )
        # Вопрос «Встреча состоялась?» - вскоре после времени встречи, а не на следующий день
        scheduler.add_job(
            _run,
            "interval",
            minutes=30,
            args=["coffee_followup", coffee_followup],
            id="coffee_followup",
            max_instances=1,
            coalesce=True,
        )
    return scheduler
