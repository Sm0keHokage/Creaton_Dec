"""Уведомления в портале и push. Push уходит вместе с уведомлением в портале, но ответ его не ждёт."""

import asyncio
import logging
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from portal.db import session_factory
from portal.domain.push import PushTarget
from portal.exceptions import PushGone
from portal.integrations.push import send_push
from portal.models import Notification, PushSubscription, UserSettings
from portal.services.profile import DEFAULT_PREFS

log = logging.getLogger(__name__)

PUSH_PARALLEL = 4

PushItem = tuple[int, PushTarget, dict[str, Any]]

# Пока работает приложение (lifespan), push отправляется фоновой задачей после ответа.
# В CLI и тестах цикл событий живёт недолго, поэтому там push уходит сразу.
_background = False
_tasks: set[asyncio.Task] = set()
STOP_WAIT_SECONDS = 5.0


def start_background_push() -> None:
    global _background
    _background = True


async def stop_background_push() -> None:
    """Остановка приложения: начатые отправки успевают закончиться, новые идут сразу."""
    global _background
    _background = False
    if _tasks:
        _, pending = await asyncio.wait(set(_tasks), timeout=STOP_WAIT_SECONDS)
        for task in pending:
            task.cancel()


async def _enabled(session: AsyncSession, employee_id: int, kind: str) -> bool:
    row = await session.get(UserSettings, employee_id)
    prefs = dict(DEFAULT_PREFS)
    if row is not None:
        prefs.update(row.notification_prefs or {})
    return bool(prefs.get(kind, True))


async def notify(
    session: AsyncSession,
    employee_id: int,
    kind: str,
    title: str,
    body: str | None = None,
    url: str | None = None,
    payload: dict[str, Any] | None = None,
) -> Notification:
    """Уведомление в портале создаётся всегда; push - если тип включён в настройках.

    Коммит делает вызывающий код, push отправляется после коммита через send_pending_push.
    """
    data = dict(payload or {})
    if url:
        data["url"] = url
    data["push"] = await _enabled(session, employee_id, kind)
    notification = Notification(employee_id=employee_id, type=kind, title=title, body=body, payload=data)
    session.add(notification)
    return notification


def _message(notification: Notification) -> dict[str, Any]:
    return {
        "title": notification.title,
        "body": notification.body,
        "url": notification.payload.get("url"),
        "notification_id": notification.id,
        "type": notification.type,
    }


async def send_pending_push(session: AsyncSession, notifications: list[Notification]) -> None:
    """Подписки читаются в сессии вызывающего кода, а отправка идёт без неё: сессия запроса
    закрывается вместе с ответом."""
    wanted = [n for n in notifications if n.payload.get("push")]
    if not wanted:
        return
    subscriptions = (
        await session.scalars(
            select(PushSubscription).where(PushSubscription.employee_id.in_({n.employee_id for n in wanted}))
        )
    ).all()
    items: list[PushItem] = [
        (sub.id, PushTarget(sub.endpoint, sub.p256dh, sub.auth), _message(notification))
        for notification in wanted
        for sub in subscriptions
        if sub.employee_id == notification.employee_id
    ]
    if not items:
        return
    if _background:
        task = asyncio.create_task(deliver_push(items))
        _tasks.add(task)
        task.add_done_callback(_tasks.discard)
    else:
        await deliver_push(items)


async def deliver_push(items: list[PushItem]) -> None:
    # webpush идёт в общем пуле потоков (asyncio.to_thread): не больше PUSH_PARALLEL отправок сразу,
    # чтобы сотни медленных push не задерживали загрузку вложений и другие to_thread
    limit = asyncio.Semaphore(PUSH_PARALLEL)

    async def one(target, message):
        async with limit:
            return await send_push(target, message)

    results = await asyncio.gather(
        *(one(target, message) for _, target, message in items), return_exceptions=True
    )
    gone: set[int] = set()
    for (sub_id, _, _), result in zip(items, results, strict=True):
        if isinstance(result, PushGone):
            gone.add(sub_id)
        elif isinstance(result, Exception):
            log.warning("push failed: %r", result)
    if not gone:
        return
    try:
        async with session_factory()() as session:
            await session.execute(delete(PushSubscription).where(PushSubscription.id.in_(gone)))
            await session.commit()
    except Exception:  # noqa: BLE001
        log.exception("could not remove expired push subscriptions")
