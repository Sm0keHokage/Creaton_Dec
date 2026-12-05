"""Помощник: стартовое меню, диалог, заявка из диалога, обратная связь, оператор."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from portal.db import get_session
from portal.dependencies import get_current_user
from portal.domain.user import CurrentUser
from portal.exceptions import TicketError
from portal.models import BotNode
from portal.schemas.bot import BotConfirmIn, BotDialogIn, BotFeedbackIn, BotMessageIn, BotReply
from portal.services import bot as bot_service

router = APIRouter(prefix="/bot", tags=["Помощник"])


def _ticket_error(exc: TicketError) -> HTTPException:
    detail = {"detail": exc.detail, "errors": exc.errors} if exc.errors else exc.detail
    return HTTPException(exc.status_code, detail)


@router.get("/start", response_model=BotReply, summary="Приветствие «Чем помочь?» и 5 быстрых кнопок")
async def start(user: CurrentUser = Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    return await bot_service.start(session, user)


@router.post(
    "/message",
    response_model=BotReply,
    summary="Текст сотрудника (через rag-service /assist) или нажатие кнопки дерева (node_id)",
)
async def message(
    body: BotMessageIn,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    if body.node_id is not None:
        node = await session.get(BotNode, body.node_id)
        if node is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Кнопка не найдена")
        return await bot_service.press_node(session, user, node)
    if not body.text or not body.text.strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Нужен текст или node_id")
    return await bot_service.message(
        session,
        user,
        body.text.strip(),
        [h.model_dump() for h in body.history],
        body.draft.model_dump() if body.draft else None,
    )


@router.post(
    "/confirm-ticket", response_model=BotReply, summary="«Отправить»: заявка тем же кодом, что и форма"
)
async def confirm_ticket(
    body: BotConfirmIn,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    try:
        return await bot_service.confirm(session, user, body.service_id, body.fields)
    except TicketError as exc:
        raise _ticket_error(exc) from exc


@router.post("/feedback", response_model=BotReply, summary="«Это помогло / Не помогло»")
async def feedback(
    body: BotFeedbackIn,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    return await bot_service.feedback(
        session, user, body.helped, [h.model_dump() for h in body.history], body.context
    )


@router.post("/free-form", response_model=BotReply, summary="Заявка своими словами из текста диалога")
async def free_form(
    body: BotDialogIn,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    try:
        return await bot_service.free_form_from_dialog(
            session, user, [h.model_dump() for h in body.history], body.text, body.suggested_category_id
        )
    except TicketError as exc:
        raise _ticket_error(exc) from exc


@router.post("/operator", response_model=BotReply, summary="Позвать оператора")
async def operator(
    body: BotDialogIn,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    try:
        return await bot_service.operator(
            session, user, [h.model_dump() for h in body.history], body.text, body.suggested_category_id
        )
    except TicketError as exc:
        raise _ticket_error(exc) from exc
