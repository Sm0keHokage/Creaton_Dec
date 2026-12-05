"""Схемы профиля и настроек."""

from datetime import date

from pydantic import BaseModel, Field

from portal.schemas.common import ApiModel
from portal.schemas.home import Modules


class DepartmentOut(ApiModel):
    id: int
    name: str
    is_finance_function: bool


class SettingsOut(ApiModel):
    hide_from_feed: bool
    onboarding_done: bool
    hidden_cards: list[str]
    notification_prefs: dict[str, bool]


class NotificationTypeOut(ApiModel):
    type: str
    label: str
    enabled: bool


class MeOut(ApiModel):
    id: int
    ad_login: str
    fio: str
    email: str | None
    phone: str | None
    position: str | None
    department: DepartmentOut | None
    business_unit: str
    business_unit_name: str
    site: str | None
    hire_date: date | None
    tenure_days: int | None
    is_newbie: bool
    is_manager: bool
    is_finance_function: bool
    roles: list[str]
    balance: int | None = Field(None, description="Гранулы, если модуль признания включён")
    settings: SettingsOut
    notification_types: list[NotificationTypeOut]
    modules: Modules


class SettingsPatch(BaseModel):
    hide_from_feed: bool | None = None
    onboarding_done: bool | None = None
    hidden_cards: list[str] | None = Field(None, max_length=200)


class NotificationSettingsPatch(BaseModel):
    prefs: dict[str, bool]
