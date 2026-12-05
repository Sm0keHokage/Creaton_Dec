"""Каталог: категории, услуги, фильтры, сортировка по популярности."""

import logging
from collections import defaultdict
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from portal.config import get_settings
from portal.domain.user import CurrentUser
from portal.models import SERVICE_TYPES, Category, Favorite, Service
from portal.schemas.catalog import (
    CategoryOut,
    CategoryServices,
    CategoryShort,
    FormField,
    ServiceCard,
    ServiceDetail,
)
from portal.seed.catalog_structure import BUSINESS_UNITS
from portal.services.forms import resolved_fields
from portal.services.stats import history_values, popularity_map, requests_map

log = logging.getLogger(__name__)

SLA_FILTERS = {"1": (0, 1), "3": (0, 3), "more": (4, 10_000)}


def plural_days(n: int) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return f"{n} дня"  # «до 1 дня», «до 21 дня»
    return f"{n} дней"


def sla_label(days: int) -> str:
    return f"до {plural_days(days)}"


def visible_for_bu(service: Service, business_unit: str) -> bool:
    return not service.business_units or business_unit in service.business_units


def unavailable_reason(service: Service) -> str:
    units = ", ".join(BUSINESS_UNITS.get(code, code) for code in service.business_units or [])
    return (
        f"Услуга оформляется только для бизнес-единиц: {units}. "
        "Опишите задачу своими словами, и заявку направят по вашей бизнес-единице"
    )


# Сколько услуг помещается в «Избранное»
FAVORITES_LIMIT = 8


async def favorite_ids(session: AsyncSession, employee_id: int) -> set[int]:
    """Услуги, видимые в «Избранном»: опубликованные и в пределах лимита, как в split_favorites.
    Строка сверх лимита (услугу сняли и снова опубликовали) звёздочкой не помечается."""
    return set(
        (
            await session.scalars(
                select(Favorite.service_id)
                .join(Service, Service.id == Favorite.service_id)
                .where(Favorite.employee_id == employee_id, Service.is_active.is_(True))
                .order_by(Favorite.position, Favorite.created_at)
                .limit(FAVORITES_LIMIT)
            )
        ).all()
    )


def to_card(
    service: Service,
    popularity: dict[int, float],
    favorites: set[int],
    is_top: bool = False,
    *,
    business_unit: str | None = None,
) -> ServiceCard:
    """Без business_unit (бизнес-единица сотрудника) карточка помечается доступной."""
    return ServiceCard(
        id=service.id,
        code=service.code,
        name=service.name,
        category=CategoryShort(
            id=service.category.id, code=service.category.code, name=service.category.name
        ),
        type=service.type,
        type_label=SERVICE_TYPES.get(service.type, service.type),
        sla_days=service.sla_days,
        sla_label=sla_label(service.sla_days),
        is_finance=service.is_finance,
        external_url=service.external_url,
        is_favorite=service.id in favorites,
        popularity=popularity.get(service.id, 0.0),
        is_top=is_top,
        business_units=service.business_units,
        available=business_unit is None or visible_for_bu(service, business_unit),
    )


async def active_services(session: AsyncSession) -> list[Service]:
    return list((await session.scalars(select(Service).where(Service.is_active.is_(True)))).all())


async def services_by_ids(session: AsyncSession, ids: list[int]) -> dict[int, Service]:
    if not ids:
        return {}
    rows = (
        await session.scalars(select(Service).where(Service.id.in_(ids), Service.is_active.is_(True)))
    ).all()
    return {s.id: s for s in rows}


async def list_categories(session: AsyncSession, user: CurrentUser) -> list[CategoryOut]:
    """Порядок - по числу обращений; «Финансы и учёт» первой только для финансовой функции."""
    categories = (await session.scalars(select(Category))).all()
    requests = await requests_map(session)
    counts: dict[int, int] = defaultdict(int)
    totals: dict[int, int] = defaultdict(int)
    for service in await active_services(session):
        counts[service.category_id] += 1
        totals[service.category_id] += requests.get(service.id, 0)

    def order(category: Category) -> tuple:
        finance_first = category.code == "finance" and user.is_finance_function
        return (not finance_first, -totals[category.id], category.sort_order, category.id)

    return [
        CategoryOut(
            id=c.id,
            code=c.code,
            name=c.name,
            description=c.description,
            icon=c.icon,
            services_count=counts[c.id],
            requests_year=totals[c.id],
        )
        for c in sorted(categories, key=order)
        if counts[c.id] > 0
    ]


async def category_services(
    session: AsyncSession,
    user: CurrentUser,
    category: Category,
    service_type: str | None = None,
    sla: str | None = None,
    my_bu: bool = False,
) -> CategoryServices:
    services = [s for s in await active_services(session) if s.category_id == category.id]
    popularity = await popularity_map(session)
    services.sort(key=lambda s: (-popularity.get(s.id, 0.0), s.name))
    top_ids = {s.id for s in services[:3] if popularity.get(s.id, 0.0) > 0}
    favorites = await favorite_ids(session, user.id)
    requests = await requests_map(session)

    filtered = services
    if service_type:
        filtered = [s for s in filtered if s.type == service_type]
    if sla in SLA_FILTERS:
        low, high = SLA_FILTERS[sla]
        filtered = [s for s in filtered if low <= s.sla_days <= high]
    if my_bu:
        filtered = [s for s in filtered if visible_for_bu(s, user.employee.business_unit)]

    category_out = CategoryOut(
        id=category.id,
        code=category.code,
        name=category.name,
        description=category.description,
        icon=category.icon,
        services_count=len(services),
        requests_year=sum(requests.get(s.id, 0) for s in services),
    )
    return CategoryServices(
        category=category_out,
        total=len(filtered),
        items=[
            to_card(s, popularity, favorites, s.id in top_ids, business_unit=user.employee.business_unit)
            for s in filtered
        ],
        breadcrumbs=[
            {"title": "Каталог", "path": "/catalog"},
            {"title": category.name, "category_id": category.id},
        ],
    )


def form_fields(
    service: Service, user: CurrentUser, prefill: dict[str, Any] | None = None
) -> list[FormField]:
    """prefill - значения из прошлых заявок сотрудника по этой услуге (РК-2): становятся значением
    по умолчанию, сотрудник подтверждает или меняет их."""
    fields = []
    for item in resolved_fields(service.form_schema or {}, user):
        if prefill and not item["hidden"] and prefill.get(item["name"]) not in (None, ""):
            item["default"] = prefill[item["name"]]
        try:
            fields.append(FormField.model_validate(item))
        except ValidationError as exc:
            # Битое поле, сохранённое до проверки в админке, не должно ронять карточку услуги
            log.warning("service %s: bad form field %s: %s", service.code, item.get("name"), exc)
    return fields


async def service_detail(session: AsyncSession, user: CurrentUser, service: Service) -> ServiceDetail:
    popularity = await popularity_map(session)
    favorites = await favorite_ids(session, user.id)
    card = to_card(service, popularity, favorites, business_unit=user.employee.business_unit)
    prefill = (await history_values(session, user.id, [service.id])).get(service.id)
    return ServiceDetail(
        **card.model_dump(),
        description=service.description,
        unavailable_reason=None if card.available else unavailable_reason(service),
        form=form_fields(service, user, prefill),
        breadcrumbs=[
            {"title": "Каталог", "path": "/catalog"},
            {"title": service.category.name, "category_id": service.category_id},
            {"title": service.name, "service_id": service.id},
        ],
    )


def external_links() -> dict[str, str]:
    settings = get_settings()
    return {"$idm_url": settings.idm_url, "$water_url": settings.water_url, "$car_url": settings.car_url}
