"""Кофе-встречи: настройки, текущая пара, время, «Встреча состоялась?», сообщения, жалобы."""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from portal.db import get_session
from portal.dependencies import get_current_user, require_module, require_roles
from portal.domain.user import CurrentUser
from portal.exceptions import RecognitionError
from portal.schemas.coffee import (
    CoffeeCurrent,
    CoffeeMessageIn,
    CoffeeMessageOut,
    CoffeePairOut,
    CoffeeProfileIn,
    CoffeeProfileOut,
    ComplaintIn,
    ComplaintOut,
    MatchOut,
    MetIn,
    ProposeTimeIn,
)
from portal.schemas.common import OkResponse, Page
from portal.services import coffee as svc

router = APIRouter(prefix="/coffee", tags=["Кофе-встречи"], dependencies=[Depends(require_module("coffee"))])


def _error(exc: RecognitionError) -> HTTPException:
    detail = {"detail": exc.detail, "errors": exc.errors} if exc.errors else exc.detail
    return HTTPException(exc.status_code, detail)


@router.get("/profile", response_model=CoffeeProfileOut, summary="Настройки участия")
async def get_profile(
    user: CurrentUser = Depends(get_current_user), session: AsyncSession = Depends(get_session)
):
    return await svc.profile_out(session, user)


@router.put(
    "/profile",
    response_model=CoffeeProfileOut,
    summary="Включить участие и настроить: частота, формат, интересы, пауза, видимость, канал",
)
async def put_profile(
    body: CoffeeProfileIn,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    return await svc.update_profile(session, user, body.model_dump())


@router.get("/current", response_model=CoffeeCurrent, summary="Текущая пара и счётчик новых знакомств")
async def current(
    user: CurrentUser = Depends(get_current_user), session: AsyncSession = Depends(get_session)
):
    return await svc.current(session, user)


async def _pair(session: AsyncSession, user: CurrentUser, action) -> CoffeePairOut:
    try:
        pair = await action()
    except RecognitionError as exc:
        raise _error(exc) from exc
    return await svc.pair_out(session, pair, user.id)


@router.post("/{pair_id}/propose-time", response_model=CoffeePairOut, summary="Предложить время встречи")
async def propose_time(
    pair_id: int,
    body: ProposeTimeIn,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    return await _pair(session, user, lambda: svc.propose_time(session, user, pair_id, body.meeting_at))


@router.post(
    "/{pair_id}/met",
    response_model=CoffeePairOut,
    summary="«Встреча состоялась?» Отвечает каждый участник после времени встречи",
)
async def met(
    pair_id: int,
    body: MetIn,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    return await _pair(session, user, lambda: svc.mark_met(session, user, pair_id, body.met))


@router.post("/{pair_id}/skip", response_model=CoffeePairOut, summary="Пропустить встречу в этом периоде")
async def skip(
    pair_id: int, user: CurrentUser = Depends(get_current_user), session: AsyncSession = Depends(get_session)
):
    return await _pair(session, user, lambda: svc.skip(session, user, pair_id))


@router.post("/{pair_id}/complain", response_model=OkResponse, summary="Пожаловаться на встречу")
async def complain(
    pair_id: int,
    body: ComplaintIn,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    try:
        await svc.complain(session, user, pair_id, body.text)
    except RecognitionError as exc:
        raise _error(exc) from exc
    return OkResponse()


@router.get("/{pair_id}/messages", response_model=list[CoffeeMessageOut], summary="Сообщения своей пары")
async def messages(
    pair_id: int, user: CurrentUser = Depends(get_current_user), session: AsyncSession = Depends(get_session)
):
    try:
        return await svc.list_messages(session, user, pair_id)
    except RecognitionError as exc:
        raise _error(exc) from exc


@router.post(
    "/{pair_id}/messages",
    response_model=CoffeeMessageOut,
    status_code=201,
    summary="Написать своей паре, пока встреча не завершена",
)
async def post_message(
    pair_id: int,
    body: CoffeeMessageIn,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    try:
        return await svc.post_message(session, user, pair_id, body.text)
    except RecognitionError as exc:
        raise _error(exc) from exc


# --- администрирование ---


@router.post(
    "/match",
    response_model=MatchOut,
    summary="Подобрать пары сейчас (обычно - фоновая задача)",
    dependencies=[Depends(require_roles("portal_admin", "hr_admin"))],
)
async def run_match(session: AsyncSession = Depends(get_session)):
    # Если подбор уже идёт (плановый или второе нажатие), не ждём его, а сразу отвечаем 409
    try:
        return MatchOut(**await svc.match(session, wait=False))
    except RecognitionError as exc:
        raise _error(exc) from exc


@router.get(
    "/complaints",
    response_model=Page[ComplaintOut],
    summary="Жалобы по встречам",
    dependencies=[Depends(require_roles("hr_admin", "portal_admin"))],
)
async def complaints(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
):
    rows, total = await svc.complaints(session, limit, offset)
    return Page[ComplaintOut](
        items=[
            ComplaintOut(
                id=r.id, pair_id=r.pair_id, author_id=r.author_id, text=r.text, created_at=r.created_at
            )
            for r in rows
        ],
        total=total,
        limit=limit,
        offset=offset,
    )
