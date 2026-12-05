"""Каталог (ФТ-12...ФТ-18), «Избранное» (ФТ-19, ФТ-20), «Частые» (ФТ-21), главная (ФТ-1, ФТ-4)."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from portal.api.deps import get_current_user
from portal.db import get_session
from portal.models import Category, Service
from portal.schemas.catalog import CategoryOut, CategoryServices, ServiceCard, ServiceDetail
from portal.schemas.home import FrequentItemOut, FrequentOut, HomeResponse
from portal.services import catalog as catalog_service
from portal.services import favorites as favorites_service
from portal.services.home import build_home
from portal.services.profile import CurrentUser

router = APIRouter(tags=["Каталог и главная"])

# Каталог персональный (звёзды, порядок для финансовой функции), поэтому кэш только в браузере
CATALOG_CACHE = "private, max-age=60"


@router.get("/home", response_model=HomeResponse, summary="Главная с учётом правил персонализации")
async def home(user: CurrentUser = Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    return await build_home(session, user)


@router.get("/categories", response_model=list[CategoryOut], summary="Категории каталога по числу обращений")
async def categories(
    response: Response,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    response.headers["Cache-Control"] = CATALOG_CACHE
    return await catalog_service.list_categories(session, user)


@router.get(
    "/categories/{category_id}/services",
    response_model=CategoryServices,
    summary="Услуги категории: фильтры по типу, сроку и бизнес-единице, сортировка по популярности",
)
async def category_services(
    category_id: int,
    response: Response,
    type: Literal["broken", "new", "access", "info"] | None = Query(None, description="Тип услуги"),
    sla: Literal["1", "3", "more"] | None = Query(None, description="Срок: до 1 дня, до 3 дней, дольше"),
    my_bu: bool = Query(False, description="Только моя бизнес-единица"),
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    category = await session.get(Category, category_id)
    if category is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Категория не найдена")
    response.headers["Cache-Control"] = CATALOG_CACHE
    return await catalog_service.category_services(session, user, category, type, sla, my_bu)


@router.get("/services/{service_id}", response_model=ServiceDetail, summary="Карточка услуги с формой")
async def service_detail(
    service_id: int,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    service = await session.get(Service, service_id)
    if service is None or not service.is_active:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Услуга не найдена")
    return await catalog_service.service_detail(session, user, service)


class FavoritesOrder(BaseModel):
    service_ids: list[int]


def _favorite_error(exc: favorites_service.FavoriteError) -> HTTPException:
    return HTTPException(exc.status_code, exc.detail)


@router.get("/favorites", response_model=list[ServiceCard], summary="«Избранное», до 8 услуг")
async def favorites(
    user: CurrentUser = Depends(get_current_user), session: AsyncSession = Depends(get_session)
):
    return await favorites_service.list_favorites(session, user)


@router.put(
    "/favorites/order", response_model=list[ServiceCard], summary="Порядок «Избранного» (перетаскивание)"
)
async def favorites_order(
    body: FavoritesOrder,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    try:
        return await favorites_service.reorder_favorites(session, user, body.service_ids)
    except favorites_service.FavoriteError as exc:
        raise _favorite_error(exc) from exc


@router.put("/favorites/{service_id}", response_model=list[ServiceCard], summary="Добавить в «Избранное»")
async def add_favorite(
    service_id: int,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    try:
        return await favorites_service.add_favorite(session, user, service_id)
    except favorites_service.FavoriteError as exc:
        raise _favorite_error(exc) from exc


@router.delete("/favorites/{service_id}", response_model=list[ServiceCard], summary="Убрать из «Избранного»")
async def remove_favorite(
    service_id: int,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    return await favorites_service.remove_favorite(session, user, service_id)


@router.get("/frequent", response_model=FrequentOut, summary="«Частые запросы»")
async def frequent(
    user: CurrentUser = Depends(get_current_user), session: AsyncSession = Depends(get_session)
):
    result = await favorites_service.frequent(session, user)
    return FrequentOut(
        basis=result.basis,
        caption=result.caption,
        items=[
            FrequentItemOut(service=i.service, count=i.count, last_ticket_id=i.last_ticket_id)
            for i in result.items
        ],
    )
