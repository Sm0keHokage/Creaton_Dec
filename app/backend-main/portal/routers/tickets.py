"""Заявки: форма услуги, свободная форма, «Мои заявки», «Повторить», ответ исполнителю,
вложения."""

import asyncio
import codecs
import os
import re
import uuid
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from portal.config import get_settings
from portal.db import get_session
from portal.dependencies import get_current_user
from portal.domain.user import CurrentUser
from portal.exceptions import TicketError
from portal.models import Attachment, Service
from portal.schemas.catalog import CategoryShort
from portal.schemas.common import Page
from portal.schemas.tickets import (
    AttachmentOut,
    CategorySuggestion,
    FreeFormCreate,
    RepeatPrefill,
    TicketCreate,
    TicketCreated,
    TicketOut,
    TicketRatingIn,
    TicketReply,
    TicketShort,
)
from portal.services import tickets as ticket_service
from portal.services.catalog import service_detail

router = APIRouter(tags=["Заявки"])

CHUNK = 1024 * 1024
UNSUPPORTED = "Можно прикрепить фото, скриншот, PDF или текст"
# Управляющие символы, которых не бывает в тексте (табуляция и переводы строк допустимы)
CONTROL_BYTES = re.compile(rb"[\x00-\x08\x0e-\x1f]")
# Расширение - по найденному типу: исполнитель не должен получить .bat или .html под видом текста
EXTENSIONS = {
    "image/jpeg": (".jpg", ".jpeg"),
    "image/png": (".png",),
    "image/webp": (".webp",),
    "image/heic": (".heic", ".heif"),
    "application/pdf": (".pdf",),
    "text/plain": (".txt", ".log"),
}


def _error(exc: TicketError) -> HTTPException:
    detail = {"detail": exc.detail, "errors": exc.errors} if exc.errors else exc.detail
    return HTTPException(exc.status_code, detail)


@router.post("/tickets", response_model=TicketCreated, status_code=201, summary="Заявка по форме услуги")
async def create_ticket(
    body: TicketCreate,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    try:
        ticket = await ticket_service.create_ticket(
            session,
            user,
            body.service_id,
            body.fields,
            body.attachment_ids,
            body.search_id,
            source="repeat" if body.repeat_of_id else "portal",
            repeat_of_id=body.repeat_of_id,
        )
    except TicketError as exc:
        raise _error(exc) from exc
    out = await ticket_service.to_out(session, user, ticket)
    sla = f", срок - до {ticket.due_at:%d.%m.%Y}" if ticket.due_at else ""
    return TicketCreated(ticket=out, message=f"Заявка № {ticket.number} создана{sla}")


@router.post(
    "/tickets/free-form",
    response_model=TicketCreated,
    status_code=201,
    summary="Заявка своими словами: уходит на 1-ю линию с предложенной категорией",
)
async def create_free_form(
    body: FreeFormCreate,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    try:
        ticket = await ticket_service.create_free_form(
            session,
            user,
            body.text,
            body.description,
            body.urgency,
            body.category_id,
            body.attachment_ids,
            body.search_id,
        )
    except TicketError as exc:
        raise _error(exc) from exc
    out = await ticket_service.to_out(session, user, ticket)
    return TicketCreated(ticket=out, message=f"Заявка № {ticket.number} создана и передана на 1-ю линию")


@router.get(
    "/tickets/free-form/category",
    response_model=CategorySuggestion,
    summary="Категория, которую система предлагает для текста свободной формы",
)
async def free_form_category(
    text: str = Query(..., min_length=2, max_length=2000),
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    category = await ticket_service.suggest_category(session, text)
    return CategorySuggestion(
        category=CategoryShort(id=category.id, code=category.code, name=category.name) if category else None
    )


@router.get("/tickets", response_model=Page[TicketShort], summary="Мои заявки, постранично")
async def list_tickets(
    status_group: Literal["active", "waiting", "closed"] | None = Query(None, alias="status"),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    rows, total = await ticket_service.list_tickets(session, user, status_group, limit, offset)
    return Page[TicketShort](
        items=[ticket_service.to_short(t) for t in rows], total=total, limit=limit, offset=offset
    )


@router.get("/tickets/{ticket_id}", response_model=TicketOut, summary="Карточка заявки с историей этапов")
async def get_ticket(
    ticket_id: int,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    try:
        ticket = await ticket_service.get_own_ticket(session, user, ticket_id)
    except TicketError as exc:
        raise _error(exc) from exc
    return await ticket_service.to_out(session, user, ticket)


@router.post(
    "/tickets/{ticket_id}/repeat",
    response_model=RepeatPrefill,
    summary="«Повторить»: форма услуги с полями прошлой заявки (заявка не создаётся)",
)
async def repeat_ticket(
    ticket_id: int,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    try:
        ticket = await ticket_service.get_own_ticket(session, user, ticket_id)
    except TicketError as exc:
        raise _error(exc) from exc
    service = await session.get(Service, ticket.service_id) if ticket.service_id else None
    if service is None or not service.is_active:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Эту заявку нельзя повторить: услуги больше нет")
    detail = await service_detail(session, user, service)
    editable = {f.name for f in detail.form if not f.hidden and f.type != "file"}
    return RepeatPrefill(
        service=detail,
        fields={k: v for k, v in (ticket.fields or {}).items() if k in editable},
        repeat_of_id=ticket.id,
    )


@router.post(
    "/tickets/{ticket_id}/reply",
    response_model=TicketOut,
    summary="Ответ исполнителю на «Запрос данных» или «На проверке»",
)
async def reply(
    ticket_id: int,
    body: TicketReply,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    try:
        ticket = await ticket_service.get_own_ticket(session, user, ticket_id)
        ticket = await ticket_service.reply(session, user, ticket, body.text, body.attachment_ids)
    except TicketError as exc:
        raise _error(exc) from exc
    return await ticket_service.to_out(session, user, ticket)


@router.post(
    "/tickets/{ticket_id}/rating",
    response_model=TicketOut,
    summary="Оценить выполненную заявку от 1 до 5",
)
async def rate(
    ticket_id: int,
    body: TicketRatingIn,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    try:
        ticket = await ticket_service.get_own_ticket(session, user, ticket_id)
        ticket = await ticket_service.rate_ticket(session, user, ticket, body.rating)
    except TicketError as exc:
        raise _error(exc) from exc
    return await ticket_service.to_out(session, user, ticket)


def _sniff(head: bytes) -> str | None:
    """Тип файла по первым байтам: не доверяем Content-Type от клиента."""
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    if head[4:8] == b"ftyp" and head[8:12] in (b"heic", b"heix", b"mif1", b"msf1", b"heif"):
        return "image/heic"
    if head.startswith(b"%PDF-"):
        return "application/pdf"
    if CONTROL_BYTES.search(head):
        return None
    # Первые 64 байта могут оборвать многобайтовый символ UTF-8
    for cut in range(4):
        try:
            head[: len(head) - cut].decode("utf-8")
            return "text/plain"
        except UnicodeDecodeError:
            continue
    return None


def _check_text(decoder: codecs.IncrementalDecoder, data: bytes) -> None:
    """Текст проверяется целиком, а не только по первым байтам."""
    try:
        decoder.decode(data, final=not data)
    except UnicodeDecodeError as exc:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, UNSUPPORTED) from exc
    if CONTROL_BYTES.search(data):
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, UNSUPPORTED)


def _filename(original: str | None, kind: str) -> str:
    name = Path(Path(original or "").name or "file")
    allowed = EXTENSIONS[kind]
    suffix = name.suffix if name.suffix.lower() in allowed else allowed[0]
    return f"{name.stem[:240] or 'file'}{suffix}"


@router.post(
    "/attachments",
    response_model=AttachmentOut,
    status_code=201,
    summary="Загрузка вложения (фото до 10 МБ, скриншот, PDF) до отправки заявки",
)
async def upload_attachment(
    file: UploadFile = File(...),
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    settings = get_settings()
    limit = settings.upload_max_mb * 1024 * 1024
    pending, pending_size = await ticket_service.reserve_pending_room(session, user)
    too_many = "Слишком много неотправленных вложений: сначала отправьте заявку с ними"
    if pending >= settings.upload_pending_max_files:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, too_many)
    room = settings.upload_pending_max_mb * 1024 * 1024 - pending_size
    head = await file.read(64)
    kind = _sniff(head)
    if kind is None or kind not in settings.upload_type_set:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, UNSUPPORTED)
    decoder = codecs.getincrementaldecoder("utf-8")() if kind == "text/plain" else None
    attachment_id = uuid.uuid4()
    directory = Path(settings.upload_dir) / str(user.id)
    await asyncio.to_thread(directory.mkdir, parents=True, exist_ok=True)
    path = directory / attachment_id.hex
    size = 0
    data = head
    # Запись на диск - в потоке, чтобы не держать цикл событий
    out = await asyncio.to_thread(path.open, "wb")
    try:
        while data:
            size += len(data)
            if size > limit:
                raise HTTPException(
                    status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, f"Файл больше {settings.upload_max_mb} МБ"
                )
            if size > room:
                raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, too_many)
            if decoder is not None:
                _check_text(decoder, data)
            await asyncio.to_thread(out.write, data)
            data = await file.read(CHUNK)
        if decoder is not None:
            # Оборванный в конце символ UTF-8 тоже не текст
            _check_text(decoder, b"")
    except HTTPException:
        await asyncio.to_thread(out.close)
        await asyncio.to_thread(path.unlink, missing_ok=True)
        raise
    await asyncio.to_thread(out.close)
    filename = _filename(file.filename, kind)
    row = Attachment(
        id=attachment_id,
        employee_id=user.id,
        filename=filename,
        content_type=kind,
        size=size,
        storage_path=str(path),
    )
    session.add(row)
    await session.commit()
    return AttachmentOut.model_validate(row)


@router.delete(
    "/attachments/{attachment_id}",
    status_code=204,
    summary="Удалить своё вложение, ещё не прикреплённое к заявке (файл заменили или убрали из формы)",
)
async def delete_attachment(
    attachment_id: uuid.UUID,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    if not await ticket_service.delete_pending_attachment(session, user, attachment_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Вложение не найдено или уже отправлено с заявкой")


@router.get("/attachments/{attachment_id}", summary="Скачать своё вложение")
async def download_attachment(
    attachment_id: uuid.UUID,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    row = await session.get(Attachment, attachment_id)
    if (
        row is None
        or row.employee_id != user.id
        or not await asyncio.to_thread(os.path.exists, row.storage_path)
    ):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Вложение не найдено")
    return FileResponse(
        row.storage_path,
        media_type=row.content_type,
        filename=row.filename,
        headers={"X-Content-Type-Options": "nosniff"},
    )
