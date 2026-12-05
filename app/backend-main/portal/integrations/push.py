"""Web Push (VAPID). Без ключей уведомление только пишется в лог (заглушка)."""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass

from portal.config import get_settings
from portal.metrics import PUSH_SENT

log = logging.getLogger(__name__)


@dataclass
class PushTarget:
    endpoint: str
    p256dh: str
    auth: str


class PushGone(Exception):
    """Подписка больше не действует (404/410): её нужно удалить."""


def _send_sync(target: PushTarget, payload: dict, private_key: str, subject: str) -> None:
    from pywebpush import WebPushException, webpush

    try:
        webpush(
            subscription_info={
                "endpoint": target.endpoint,
                "keys": {"p256dh": target.p256dh, "auth": target.auth},
            },
            data=json.dumps(payload, ensure_ascii=False),
            vapid_private_key=private_key,
            vapid_claims={"sub": subject},
            timeout=10,
        )
    except WebPushException as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        if status in (404, 410):
            raise PushGone(target.endpoint) from exc
        raise


async def send_push(target: PushTarget, payload: dict) -> bool:
    settings = get_settings()
    if not settings.vapid_private_key:
        log.info("push (stub) to %s: %s", target.endpoint[:60], payload.get("title"))
        PUSH_SENT.labels("stub").inc()
        return True
    try:
        await asyncio.to_thread(
            _send_sync, target, payload, settings.vapid_private_key, settings.vapid_subject
        )
    except PushGone:
        PUSH_SENT.labels("gone").inc()
        raise
    except Exception as exc:  # noqa: BLE001
        log.warning("push failed: %s", exc)
        PUSH_SENT.labels("error").inc()
        return False
    PUSH_SENT.labels("ok").inc()
    return True
