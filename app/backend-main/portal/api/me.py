"""Профиль и настройки (ФТ-26, ФТ-35, ФТ-54, МФТ-19)."""

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from portal.api.deps import get_current_user
from portal.config import get_settings
from portal.db import get_session
from portal.schemas.common import ApiModel
from portal.schemas.home import Modules
from portal.seed.catalog_structure import BUSINESS_UNITS
from portal.services.profile import NOTIFICATION_TYPES, CurrentUser, get_settings_row, notification_prefs

router = APIRouter(tags=["Профиль"])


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
    settings: SettingsOut
    notification_types: list[NotificationTypeOut]
    modules: Modules


class SettingsPatch(BaseModel):
    hide_from_feed: bool | None = None
    onboarding_done: bool | None = None
    hidden_cards: list[str] | None = Field(None, max_length=200)


class NotificationSettingsPatch(BaseModel):
    prefs: dict[str, bool]


async def build_me(session: AsyncSession, user: CurrentUser) -> MeOut:
    row = await get_settings_row(session, user.id)
    await session.commit()
    prefs = notification_prefs(row)
    e = user.employee
    settings = get_settings()
    return MeOut(
        id=e.id,
        ad_login=e.ad_login,
        fio=e.fio,
        email=e.email,
        phone=e.phone,
        position=e.position,
        department=DepartmentOut(
            id=e.department.id, name=e.department.name, is_finance_function=e.department.is_finance_function
        )
        if e.department
        else None,
        business_unit=e.business_unit,
        business_unit_name=BUSINESS_UNITS.get(e.business_unit, e.business_unit),
        site=e.site,
        hire_date=e.hire_date,
        tenure_days=user.tenure_days(),
        is_newbie=user.is_newbie(),
        is_manager=user.is_manager,
        is_finance_function=user.is_finance_function,
        roles=sorted(user.roles),
        settings=SettingsOut(
            hide_from_feed=row.hide_from_feed,
            onboarding_done=row.onboarding_done,
            hidden_cards=list(row.hidden_cards or []),
            notification_prefs=prefs,
        ),
        notification_types=[
            NotificationTypeOut(type=k, label=v, enabled=prefs[k]) for k, v in NOTIFICATION_TYPES.items()
        ],
        modules=Modules(recognition=settings.module_recognition, coffee=settings.module_coffee),
    )


@router.get("/me", response_model=MeOut, summary="Текущий сотрудник, роли, настройки, флаги модулей")
async def me(
    user: CurrentUser = Depends(get_current_user), session: AsyncSession = Depends(get_session)
) -> MeOut:
    return await build_me(session, user)


@router.patch("/me/settings", response_model=MeOut, summary="Онбординг пройден, скрытые карточки")
async def patch_settings(
    body: SettingsPatch,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> MeOut:
    row = await get_settings_row(session, user.id)
    if body.hide_from_feed is not None:
        row.hide_from_feed = body.hide_from_feed
    if body.onboarding_done is not None:
        row.onboarding_done = body.onboarding_done
    if body.hidden_cards is not None:
        row.hidden_cards = sorted(set(body.hidden_cards))
    await session.commit()
    return await build_me(session, user)


@router.patch("/me/notification-settings", response_model=MeOut, summary="Типы уведомлений вкл/выкл (МФТ-19)")
async def patch_notification_settings(
    body: NotificationSettingsPatch,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> MeOut:
    unknown = set(body.prefs) - set(NOTIFICATION_TYPES)
    if unknown:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, f"Неизвестные типы: {', '.join(sorted(unknown))}"
        )
    row = await get_settings_row(session, user.id)
    prefs = notification_prefs(row)
    prefs.update(body.prefs)
    row.notification_prefs = prefs
    await session.commit()
    return await build_me(session, user)
