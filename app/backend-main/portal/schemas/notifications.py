"""Схемы центра уведомлений и подписки на push."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from portal.schemas.common import ApiModel, Page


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
