"""Центр уведомлений и подписка на push (Мобильное_ТЗ, раздел 7)."""

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from portal.api.deps import get_current_user
from portal.config import get_settings
from portal.db import get_session
from portal.models import Notification, PushSubscription
from portal.schemas.common import ApiModel, OkResponse, Page
from portal.services.profile import CurrentUser

router = APIRouter(tags=["Уведомления"])


class NotificationOut(ApiModel):
    id: int
    type: str
    title: str
    body: str | None
    payload: dict[str, Any]
    is_read: bool
    created_at: datetime


class NotificationPage(Page[NotificationOut]):
    unread: int


class PushKeys(BaseModel):
    p256dh: str = Field(max_length=255)
    auth: str = Field(max_length=255)


class PushSubscriptionIn(BaseModel):
    endpoint: str = Field(max_length=2048, pattern=r"^https://")
    keys: PushKeys
    user_agent: str | None = Field(None, max_length=512)


class PushSubscriptionOut(ApiModel):
    id: int
    endpoint: str
    created_at: datetime


class VapidKey(BaseModel):
    public_key: str | None
    enabled: bool


@router.get("/notifications", response_model=NotificationPage, summary="Уведомления, постранично")
async def notifications(
    only_unread: bool = Query(False),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    query = select(Notification).where(Notification.employee_id == user.id)
    if only_unread:
        query = query.where(Notification.is_read.is_(False))
    total = await session.scalar(select(func.count()).select_from(query.subquery())) or 0
    unread = (
        await session.scalar(
            select(func.count()).where(Notification.employee_id == user.id, Notification.is_read.is_(False))
        )
        or 0
    )
    rows = (
        await session.scalars(
            query.order_by(Notification.created_at.desc(), Notification.id.desc()).limit(limit).offset(offset)
        )
    ).all()
    return NotificationPage(
        items=[NotificationOut.model_validate(n) for n in rows],
        total=total,
        limit=limit,
        offset=offset,
        unread=unread,
    )


@router.post(
    "/notifications/{notification_id}/read", response_model=OkResponse, summary="Отметить прочитанным"
)
async def read_notification(
    notification_id: int,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    result = await session.execute(
        update(Notification)
        .where(Notification.id == notification_id, Notification.employee_id == user.id)
        .values(is_read=True)
    )
    if result.rowcount == 0:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Уведомление не найдено")
    await session.commit()
    return OkResponse()


@router.post("/notifications/read-all", response_model=OkResponse, summary="Отметить все прочитанными")
async def read_all(
    user: CurrentUser = Depends(get_current_user), session: AsyncSession = Depends(get_session)
):
    await session.execute(
        update(Notification)
        .where(Notification.employee_id == user.id, Notification.is_read.is_(False))
        .values(is_read=True)
    )
    await session.commit()
    return OkResponse()


@router.get("/push/vapid-public-key", response_model=VapidKey, summary="Публичный ключ VAPID для подписки")
async def vapid_key(user: CurrentUser = Depends(get_current_user)):
    key = get_settings().vapid_public_key or None
    return VapidKey(public_key=key, enabled=key is not None)


@router.post(
    "/push/subscriptions",
    response_model=PushSubscriptionOut,
    status_code=201,
    summary="Подписка устройства на push (после первой заявки, МФТ-18)",
)
async def subscribe(
    body: PushSubscriptionIn,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    row = await session.scalar(select(PushSubscription).where(PushSubscription.endpoint == body.endpoint))
    if row is None:
        row = PushSubscription(
            employee_id=user.id,
            endpoint=body.endpoint,
            p256dh=body.keys.p256dh,
            auth=body.keys.auth,
            user_agent=body.user_agent,
        )
        session.add(row)
    else:
        # Устройство перешло к другому сотруднику: подписка переезжает вместе с ним
        row.employee_id = user.id
        row.p256dh = body.keys.p256dh
        row.auth = body.keys.auth
        row.user_agent = body.user_agent
    await session.commit()
    return PushSubscriptionOut.model_validate(row)


@router.delete(
    "/push/subscriptions/{subscription_id}", response_model=OkResponse, summary="Отписка устройства"
)
async def unsubscribe(
    subscription_id: int,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    result = await session.execute(
        delete(PushSubscription).where(
            PushSubscription.id == subscription_id, PushSubscription.employee_id == user.id
        )
    )
    if result.rowcount == 0:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Подписка не найдена")
    await session.commit()
    return OkResponse()
