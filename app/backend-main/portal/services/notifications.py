"""Уведомления в портале и push. Push уходит вместе с уведомлением в портале."""

import logging
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from portal.domain.push import PushTarget
from portal.exceptions import PushGone
from portal.integrations.push import send_push
from portal.models import Notification, PushSubscription, UserSettings
from portal.services.profile import DEFAULT_PREFS

log = logging.getLogger(__name__)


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


async def send_pending_push(session: AsyncSession, notifications: list[Notification]) -> None:
    for notification in notifications:
        if not notification.payload.get("push"):
            continue
        subscriptions = (
            await session.scalars(
                select(PushSubscription).where(PushSubscription.employee_id == notification.employee_id)
            )
        ).all()
        message = {
            "title": notification.title,
            "body": notification.body,
            "url": notification.payload.get("url"),
            "notification_id": notification.id,
            "type": notification.type,
        }
        for sub in subscriptions:
            try:
                await send_push(PushTarget(sub.endpoint, sub.p256dh, sub.auth), message)
            except PushGone:
                await session.execute(delete(PushSubscription).where(PushSubscription.id == sub.id))
    await session.commit()
