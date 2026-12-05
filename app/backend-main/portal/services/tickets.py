"""Заявки: создание через ItiliumClient, свободная форма, «Повторить», статусы."""

import logging
import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from portal.config import get_settings
from portal.integrations.itilium import ItiliumTicket, ItiliumTicketIn, get_itilium
from portal.metrics import TICKETS_CREATED
from portal.models import (
    FINAL_STATUSES,
    STATUS_LABELS,
    WAITING_STATUSES,
    Attachment,
    Category,
    Employee,
    SearchLog,
    Service,
    Ticket,
    TicketStatusHistory,
    utcnow,
)
from portal.schemas.catalog import CategoryShort
from portal.schemas.tickets import AttachmentOut, Stage, StatusHistoryItem, TicketOut, TicketShort
from portal.search.holder import get_index
from portal.services.catalog import favorite_ids, to_card, visible_for_bu
from portal.services.forms import FormError, validate_fields
from portal.services.notifications import notify, send_pending_push
from portal.services.profile import CurrentUser
from portal.services.stats import popularity_map

log = logging.getLogger(__name__)

STATUS_GROUPS = {
    "active": set(STATUS_LABELS) - FINAL_STATUSES,
    "waiting": WAITING_STATUSES,
    "closed": FINAL_STATUSES,
}


class TicketError(Exception):
    def __init__(self, status_code: int, detail: str, errors: dict[str, str] | None = None):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail
        self.errors = errors


def stage(status: str) -> Stage:
    if status == "cancelled":
        return Stage(index=0, label="Аннулирована")
    if status in ("queued", "assigned"):
        return Stage(index=1, label="Принята")
    if status in FINAL_STATUSES:
        return Stage(index=3, label="Выполнена")
    return Stage(index=2, label="В работе")


def title_of(ticket: Ticket) -> str:
    if ticket.service is not None:
        return ticket.service.name
    text = (ticket.query_text or "").strip()
    return f"Своими словами: {text[:60]}{'...' if len(text) > 60 else ''}"


def to_short(ticket: Ticket) -> TicketShort:
    return TicketShort(
        id=ticket.id,
        number=ticket.number,
        title=title_of(ticket),
        status=ticket.status,
        status_label=STATUS_LABELS.get(ticket.status, ticket.status),
        stage=stage(ticket.status),
        waiting_for_user=ticket.status in WAITING_STATUSES,
        is_free_form=ticket.is_free_form,
        service_id=ticket.service_id,
        created_at=ticket.created_at,
        due_at=ticket.due_at,
        can_repeat=ticket.service_id is not None and ticket.service is not None and ticket.service.is_active,
    )


async def to_out(session: AsyncSession, user: CurrentUser, ticket: Ticket) -> TicketOut:
    history = (
        await session.scalars(
            select(TicketStatusHistory)
            .where(TicketStatusHistory.ticket_id == ticket.id)
            .order_by(TicketStatusHistory.created_at, TicketStatusHistory.id)
        )
    ).all()
    attachments = (await session.scalars(select(Attachment).where(Attachment.ticket_id == ticket.id))).all()
    service_card = None
    if ticket.service is not None:
        service_card = to_card(
            ticket.service, await popularity_map(session), await favorite_ids(session, user.id)
        )
    category = ticket.category or (ticket.service.category if ticket.service else None)
    return TicketOut(
        **to_short(ticket).model_dump(),
        service=service_card,
        category=CategoryShort(id=category.id, code=category.code, name=category.name) if category else None,
        fields=ticket.fields or {},
        query_text=ticket.query_text,
        description=ticket.description,
        urgency=ticket.urgency,
        executor_name=ticket.executor_name,
        executor_id=ticket.executor_id,
        closed_at=ticket.closed_at,
        updated_at=ticket.updated_at,
        source=ticket.source,
        history=[
            StatusHistoryItem(
                status=h.status,
                status_label=STATUS_LABELS.get(h.status, h.status),
                comment=h.comment,
                author=h.author,
                created_at=h.created_at,
            )
            for h in history
        ],
        attachments=[AttachmentOut.model_validate(a) for a in attachments],
        can_thank_executor=(
            get_settings().module_recognition
            and ticket.status in ("done", "closed")
            and ticket.executor_id is not None
            and ticket.executor_id != user.id
        ),
    )


async def _claim_attachments(
    session: AsyncSession, user: CurrentUser, ids: list[uuid.UUID]
) -> list[Attachment]:
    if not ids:
        return []
    rows = (
        await session.scalars(
            select(Attachment).where(Attachment.id.in_(ids), Attachment.employee_id == user.id)
        )
    ).all()
    if len(rows) != len(set(ids)) or any(a.ticket_id is not None for a in rows):
        raise TicketError(400, "Вложение не найдено или уже прикреплено к другой заявке")
    return list(rows)


async def _mark_search(
    session: AsyncSession, user: CurrentUser, search_id: int | None, service_id: int | None
):
    if not search_id:
        return
    row = await session.get(SearchLog, search_id)
    if row is not None and row.employee_id == user.id:
        row.ended_with_ticket = True
        if service_id is not None:
            row.chosen_service_id = service_id


async def _send_to_itilium(data: ItiliumTicketIn) -> ItiliumTicket:
    try:
        return await get_itilium().create_ticket(data)
    except NotImplementedError as exc:
        raise TicketError(503, "Итилиум не подключён") from exc
    except Exception as exc:  # noqa: BLE001
        log.exception("itilium create failed")
        raise TicketError(502, "Не удалось передать заявку в Итилиум, попробуйте ещё раз") from exc


async def _finish(
    session: AsyncSession,
    user: CurrentUser,
    ticket: Ticket,
    attachments: list[Attachment],
    created: ItiliumTicket,
    source: str,
) -> Ticket:
    for attachment in attachments:
        attachment.ticket_id = ticket.id
    session.add(
        TicketStatusHistory(ticket_id=ticket.id, status=created.status, comment="Заявка зарегистрирована")
    )
    sla = f", срок - {ticket.due_at:%d.%m.%Y}" if ticket.due_at else ""
    notification = await notify(
        session,
        user.id,
        "ticket_created",
        f"Заявка № {ticket.number} создана",
        f"{title_of(ticket)}{sla}",
        url=f"/tickets/{ticket.id}",
        payload={"ticket_id": ticket.id},
    )
    await session.commit()
    ticket = await session.get(Ticket, ticket.id, populate_existing=True)
    TICKETS_CREATED.labels(source, str(ticket.is_free_form).lower()).inc()
    try:
        await send_pending_push(session, [notification])
    except Exception:  # noqa: BLE001
        log.exception("push after ticket creation failed")
    return ticket


async def create_ticket(
    session: AsyncSession,
    user: CurrentUser,
    service_id: int,
    fields: dict[str, Any],
    attachment_ids: list[uuid.UUID] | None = None,
    search_id: int | None = None,
    source: str = "portal",
    repeat_of_id: int | None = None,
) -> Ticket:
    """Проверка полей по form_schema -> поля профиля подставляются сами -> ItiliumClient.create."""
    service = await session.get(Service, service_id)
    if service is None or not service.is_active:
        raise TicketError(404, "Услуга не найдена")
    if service.external_url:
        raise TicketError(400, "Эта услуга оформляется во внешней системе")
    if not visible_for_bu(service, user.employee.business_unit):
        raise TicketError(400, "Услуга недоступна для вашей бизнес-единицы")
    if repeat_of_id is not None:
        original = await session.get(Ticket, repeat_of_id)
        if original is None or original.employee_id != user.id:
            raise TicketError(404, "Заявка для повтора не найдена")

    try:
        cleaned = validate_fields(service.form_schema or {}, fields, user)
    except FormError as exc:
        raise TicketError(422, "Проверьте поля формы", exc.errors) from exc
    attachments = await _claim_attachments(session, user, attachment_ids or [])

    created = await _send_to_itilium(
        ItiliumTicketIn(
            service_code=service.itilium_service_code or service.code,
            service_name=service.name,
            category_code=service.category.code,
            employee_login=user.employee.ad_login,
            employee_fio=user.employee.fio,
            business_unit=user.employee.business_unit,
            site=user.employee.site,
            sla_days=service.sla_days,
            fields=cleaned,
            attachments=[{"filename": a.filename, "path": a.storage_path} for a in attachments],
        )
    )
    log_row = await session.get(SearchLog, search_id) if search_id else None
    ticket = Ticket(
        itilium_id=created.itilium_id,
        number=created.number,
        employee_id=user.id,
        service_id=service.id,
        category_id=service.category_id,
        status=created.status,
        fields=cleaned,
        urgency="normal",
        is_free_form=False,
        source=source,
        search_log_id=log_row.id if log_row is not None and log_row.employee_id == user.id else None,
        repeat_of_id=repeat_of_id,
        due_at=created.due_at,
    )
    session.add(ticket)
    await _mark_search(session, user, search_id, service.id)
    await session.flush()
    return await _finish(session, user, ticket, attachments, created, source)


async def suggest_category(session: AsyncSession, text: str) -> Category | None:
    index = await get_index(session)
    category_id = index.suggest_category(text)
    return await session.get(Category, category_id) if category_id else None


async def create_free_form(
    session: AsyncSession,
    user: CurrentUser,
    text: str,
    description: str | None,
    urgency: str = "normal",
    category_id: int | None = None,
    attachment_ids: list[uuid.UUID] | None = None,
    search_id: int | None = None,
    source: str = "portal",
) -> Ticket:
    """Свободная форма: уходит на 1-ю линию с предложенной категорией."""
    suggested = await suggest_category(session, f"{text} {description or ''}")
    chosen = await session.get(Category, category_id) if category_id else suggested
    if category_id and chosen is None:
        raise TicketError(400, "Категория не найдена")
    attachments = await _claim_attachments(session, user, attachment_ids or [])
    created = await _send_to_itilium(
        ItiliumTicketIn(
            service_code=None,
            service_name="Заявка в свободной форме",
            category_code=chosen.code if chosen else None,
            employee_login=user.employee.ad_login,
            employee_fio=user.employee.fio,
            business_unit=user.employee.business_unit,
            site=user.employee.site,
            sla_days=3,
            fields={"fio": user.employee.fio, "phone": user.employee.phone},
            description=f"{text}\n\n{description or ''}".strip(),
            urgency=urgency,
            is_free_form=True,
            attachments=[{"filename": a.filename, "path": a.storage_path} for a in attachments],
        )
    )
    log_row = await session.get(SearchLog, search_id) if search_id else None
    ticket = Ticket(
        itilium_id=created.itilium_id,
        number=created.number,
        employee_id=user.id,
        service_id=None,
        suggested_category_id=suggested.id if suggested else None,
        category_id=chosen.id if chosen else None,
        status=created.status,
        fields={},
        query_text=text,
        description=description,
        urgency=urgency,
        is_free_form=True,
        source=source,
        search_log_id=log_row.id if log_row is not None and log_row.employee_id == user.id else None,
        due_at=created.due_at,
    )
    session.add(ticket)
    await _mark_search(session, user, search_id, None)
    await session.flush()
    return await _finish(session, user, ticket, attachments, created, source)


async def list_tickets(
    session: AsyncSession, user: CurrentUser, group: str | None, limit: int, offset: int
) -> tuple[list[Ticket], int]:
    query = select(Ticket).where(Ticket.employee_id == user.id)
    if group in STATUS_GROUPS:
        query = query.where(Ticket.status.in_(STATUS_GROUPS[group]))
    total = await session.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = (
        await session.scalars(
            query.order_by(Ticket.created_at.desc(), Ticket.id.desc()).limit(limit).offset(offset)
        )
    ).all()
    return list(rows), int(total)


async def get_own_ticket(session: AsyncSession, user: CurrentUser, ticket_id: int) -> Ticket:
    ticket = await session.get(Ticket, ticket_id)
    # Сотрудник видит только свои заявки: на чужие - 404, чтобы не раскрывать их существование
    if ticket is None or ticket.employee_id != user.id:
        raise TicketError(404, "Заявка не найдена")
    return ticket


async def reply(
    session: AsyncSession, user: CurrentUser, ticket: Ticket, text: str, attachment_ids: list[uuid.UUID]
) -> Ticket:
    """Ответ сотрудника на «Запрос данных» или «На проверке»."""
    if ticket.status in FINAL_STATUSES:
        raise TicketError(400, "Заявка уже закрыта")
    if not ticket.itilium_id:
        raise TicketError(400, "Заявка ещё не передана в Итилиум")
    attachments = await _claim_attachments(session, user, attachment_ids)
    try:
        updated = await get_itilium().add_comment(ticket.itilium_id, user.employee.ad_login, text)
    except NotImplementedError as exc:
        raise TicketError(503, "Итилиум не подключён") from exc
    for attachment in attachments:
        attachment.ticket_id = ticket.id
    session.add(
        TicketStatusHistory(ticket_id=ticket.id, status=ticket.status, comment=text, author=user.employee.fio)
    )
    if updated is not None and updated.status != ticket.status:
        ticket.status = updated.status
        session.add(TicketStatusHistory(ticket_id=ticket.id, status=updated.status))
    ticket.updated_at = utcnow()
    await session.commit()
    ticket = await session.get(Ticket, ticket.id, populate_existing=True)
    return ticket


async def apply_changes(session: AsyncSession, changes: list[ItiliumTicket]) -> int:
    """Перенос изменений из Итилиума: статус, исполнитель, уведомления сотруднику."""
    if not changes:
        return 0
    by_id = {c.itilium_id: c for c in changes}
    tickets = (await session.scalars(select(Ticket).where(Ticket.itilium_id.in_(list(by_id))))).all()
    notifications = []
    updated = 0
    for ticket in tickets:
        change = by_id[ticket.itilium_id]
        if change.executor_name and change.executor_name != ticket.executor_name:
            ticket.executor_name = change.executor_name
            if change.executor_login:
                executor = await session.scalar(
                    select(Employee).where(Employee.ad_login == change.executor_login)
                )
                ticket.executor_id = executor.id if executor else None
        if change.category_code and ticket.is_free_form:
            final = await session.scalar(select(Category).where(Category.code == change.category_code))
            if final is not None:
                ticket.final_category_id = final.id
        if change.due_at and change.due_at != ticket.due_at:
            ticket.due_at = change.due_at
        if change.status == ticket.status:
            continue
        ticket.status = change.status
        ticket.updated_at = utcnow()
        if change.status in FINAL_STATUSES and ticket.closed_at is None:
            ticket.closed_at = change.updated_at
        session.add(TicketStatusHistory(ticket_id=ticket.id, status=change.status, comment=change.comment))
        label = STATUS_LABELS.get(change.status, change.status)
        if change.status in WAITING_STATUSES:
            notifications.append(
                await notify(
                    session,
                    ticket.employee_id,
                    "data_request",
                    f"Заявка № {ticket.number} ждёт вашего ответа",
                    f"{title_of(ticket)}: {label}",
                    url=f"/tickets/{ticket.id}",
                    payload={"ticket_id": ticket.id},
                )
            )
        else:
            notifications.append(
                await notify(
                    session,
                    ticket.employee_id,
                    "ticket_status",
                    f"Заявка № {ticket.number}: {label}",
                    title_of(ticket),
                    url=f"/tickets/{ticket.id}",
                    payload={"ticket_id": ticket.id},
                )
            )
        updated += 1
    await session.commit()
    if notifications:
        await send_pending_push(session, notifications)
    return updated
