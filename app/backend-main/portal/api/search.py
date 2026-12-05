"""Поиск: подсказки, выдача, уточнения, пустая выдача, выбор услуги."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from portal.api.deps import get_current_user
from portal.db import get_session
from portal.schemas.common import OkResponse
from portal.schemas.search import SearchClick, SearchResponse, SuggestResponse
from portal.services import search as search_service
from portal.services.profile import CurrentUser

router = APIRouter(prefix="/search", tags=["Поиск"])


@router.get("/suggest", response_model=SuggestResponse, summary="Подсказки после 2 символов: до 5 услуг")
async def suggest(
    q: str = Query(..., max_length=200),
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    return await search_service.suggest(session, user, q)


@router.get(
    "", response_model=SearchResponse, summary="Выдача по итоговой оценке, кнопки-уточнения, пустая выдача"
)
async def search(
    q: str = Query(..., min_length=1, max_length=500),
    sort: Literal["relevance", "popular"] = Query("relevance"),
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    return await search_service.search(session, user, q, sort)


@router.post("/{search_id}/click", response_model=OkResponse, summary="Сотрудник выбрал услугу из выдачи")
async def click(
    search_id: int,
    body: SearchClick,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    if not await search_service.record_click(session, user, search_id, body.service_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Поиск не найден")
    return OkResponse()
