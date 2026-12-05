"""Признание: благодарности, согласование HR, итоги квартала, гранулы."""

import logging
from datetime import date, datetime, timedelta

from rapidfuzz import fuzz
from sqlalchemy import func, or_, select, text, true
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from portal.clock import utcnow
from portal.config import get_settings
from portal.domain.recognition import CheckResult
from portal.domain.user import CurrentUser
from portal.exceptions import RecognitionError
from portal.models import (
    FINAL_STATUSES,
    THANKS_STATUSES,
    AuditLog,
    CoffeePair,
    Department,
    Employee,
    GrainLedger,
    Thanks,
    Ticket,
    UserSettings,
)
from portal.schemas.recognition import (
    EmployeeShort,
    HrThanksOut,
    ReasonOut,
    ThanksCheckOut,
    ThanksOut,
    ThanksRecipientOut,
)
from portal.services.notifications import notify, send_pending_push

log = logging.getLogger(__name__)

# Основания и единственное основание для непосредственного руководителя
REASONS = {
    "over_result": "Сверхрезультат",
    "cross_project": "Помощь в кросс-функциональном проекте",
    "beyond_duty": "Поддержка вне полномочий или рабочего времени",
    "improvement": "Реализованная задача или улучшение",
    "values": "Проявление ценностей компании",
    "other": "Другое",
}
MANAGER_REASON = (
    "team_improvement",
    "Сверхдостижение по улучшению работы команды, которое не могут оценить клиенты",
)
ALL_REASONS = {**REASONS, MANAGER_REASON[0]: MANAGER_REASON[1]}

SAME_DEPARTMENT_MESSAGE = "Благодарности внутри департамента не учитываются в программе"

FLAG_LABELS = {
    "mutual": "Взаимные благодарности в квартале",
    "pair_limit": "Больше 2 благодарностей одному получателю за квартал",
    "duplicate_text": "Текст повторяет другую благодарность или шаблон",
    "daily_limit": "Больше 5 благодарностей от отправителя за день",
}

# Шаблонные тексты: благодарность, повторяющая шаблон, отмечается
TEMPLATES = [
    "Спасибо за помощь в работе, всё было сделано быстро и качественно, приятно работать с таким коллегой",
    "Благодарю за отличную работу и оперативность, коллега всегда готов помочь и решить любой вопрос",
]


# --- кварталы ---


def quarter_of(value: date | datetime) -> str:
    return f"{value.year}-Q{(value.month - 1) // 3 + 1}"


def current_quarter() -> str:
    return quarter_of(utcnow())


def previous_quarter(quarter: str) -> str:
    year, q = int(quarter[:4]), int(quarter[-1])
    return f"{year - 1}-Q4" if q == 1 else f"{year}-Q{q - 1}"


def quarter_label(quarter: str) -> str:
    return f"{quarter[-1]} квартал {quarter[:4]}"


# --- сотрудники ---


async def employees_map(session: AsyncSession, ids: set[int]) -> dict[int, Employee]:
    if not ids:
        return {}
    rows = (await session.scalars(select(Employee).where(Employee.id.in_(ids)))).all()
    return {e.id: e for e in rows}


def employee_short(e: Employee) -> EmployeeShort:
    return EmployeeShort(
        id=e.id,
        fio=e.fio,
        position=e.position,
        department=e.department.name if e.department else None,
        site=e.site,
        business_unit=e.business_unit,
    )


async def ticket_recipients(session: AsyncSession, user: CurrentUser) -> list[ThanksRecipientOut]:
    """Люди, которые выполнили заявки сотрудника: выбор получателя без поиска по всей компании."""
    tickets = (
        await session.scalars(
            select(Ticket)
            .where(
                Ticket.employee_id == user.id,
                Ticket.executor_id.is_not(None),
                Ticket.status.in_(("done", "closed")),
            )
            .order_by(Ticket.closed_at.desc().nullslast(), Ticket.updated_at.desc(), Ticket.id.desc())
        )
    ).all()
    departments = await department_map(session)
    seen: set[int] = set()
    result: list[ThanksRecipientOut] = []
    for ticket in tickets:
        if ticket.executor_id is None or ticket.executor_id in seen:
            continue
        executor = await session.get(Employee, ticket.executor_id)
        if executor is None or not executor.is_active:
            continue
        seen.add(executor.id)
        blocked = blocked_message(user.employee, executor, departments)
        result.append(
            ThanksRecipientOut(
                employee=employee_short(executor),
                ticket_id=ticket.id,
                ticket_number=ticket.number,
                ticket_title=ticket.service.name if ticket.service else (ticket.query_text or "Заявка"),
                closed_at=ticket.closed_at,
                can_thank=blocked is None,
                blocked_message=blocked,
            )
        )
    return result


def department_roots(parents: dict[int, int | None], level: int) -> dict[int, int]:
    """Подразделение -> его департамент: предок на уровне level от корня оргструктуры.
    Подразделение выше этого уровня само считается департаментом."""
    result = {}
    for dept_id in parents:
        path, seen = [dept_id], {dept_id}
        parent = parents[dept_id]
        while parent is not None and parent in parents and parent not in seen:
            path.append(parent)
            seen.add(parent)
            parent = parents[parent]
        path.reverse()
        result[dept_id] = path[min(level, len(path) - 1)]
    return result


async def department_map(session: AsyncSession) -> dict[int, int]:
    rows = (await session.execute(select(Department.id, Department.parent_id))).all()
    return department_roots({r.id: r.parent_id for r in rows}, get_settings().thanks_department_level)


def same_department(sender: Employee, recipient: Employee, departments: dict[int, int] | None = None) -> bool:
    """Без карты департаментов сравниваются сами подразделения."""
    if sender.department_id is None or recipient.department_id is None:
        return False
    departments = departments or {}
    return departments.get(sender.department_id, sender.department_id) == departments.get(
        recipient.department_id, recipient.department_id
    )


def is_direct_manager(sender: Employee, recipient: Employee) -> bool:
    return recipient.manager_id == sender.id


def allowed_reasons(sender: Employee, recipient: Employee) -> list[ReasonOut]:
    if is_direct_manager(sender, recipient):
        return [ReasonOut(code=MANAGER_REASON[0], label=MANAGER_REASON[1])]
    return [ReasonOut(code=k, label=v) for k, v in REASONS.items()]


def blocked_message(
    sender: Employee, recipient: Employee, departments: dict[int, int] | None = None
) -> str | None:
    """Внутри департамента благодарность засчитывается, только если её пишет непосредственный руководитель."""
    if sender.id == recipient.id:
        return "Нельзя поблагодарить себя"
    if same_department(sender, recipient, departments) and not is_direct_manager(sender, recipient):
        return SAME_DEPARTMENT_MESSAGE
    return None


def check_out(result: CheckResult) -> ThanksCheckOut:
    return ThanksCheckOut(
        ok=result.ok,
        recipient=employee_short(result.recipient) if result.recipient else None,
        allowed_reasons=result.reasons,
        blocked_message=result.blocked,
        errors=result.errors,
        min_chars=get_settings().thanks_min_chars,
        remaining_chars=result.remaining,
    )


# --- проверка и создание ---


async def check_thanks(
    session: AsyncSession,
    user: CurrentUser,
    recipient_id: int | None,
    reason: str | None,
    text_value: str,
    ticket_id: int | None = None,
    coffee_pair_id: int | None = None,
) -> CheckResult:
    settings = get_settings()
    errors: dict[str, str] = {}
    source = "profile"

    if ticket_id is not None:
        # Из закрытой заявки получатель - её исполнитель
        ticket = await session.get(Ticket, ticket_id)
        if ticket is None or ticket.employee_id != user.id:
            raise RecognitionError(404, "Заявка не найдена")
        if ticket.status not in FINAL_STATUSES or ticket.status == "cancelled":
            raise RecognitionError(400, "Поблагодарить исполнителя можно после выполнения заявки")
        if ticket.executor_id is None:
            raise RecognitionError(400, "Исполнитель заявки неизвестен: выберите получателя вручную")
        recipient_id = ticket.executor_id
        source = "ticket"
    elif coffee_pair_id is not None:
        pair = await session.get(CoffeePair, coffee_pair_id)
        if pair is None or not pair.has(user.id):
            raise RecognitionError(404, "Встреча не найдена")
        if pair.status != "done":
            raise RecognitionError(400, "Поблагодарить коллегу можно после встречи")
        recipient_id = pair.partner_of(user.id)
        source = "coffee"

    if recipient_id is None:
        raise RecognitionError(422, "Выберите получателя", {"recipient_id": "Обязательное поле"})
    recipient = await session.get(Employee, recipient_id)
    if recipient is None or not recipient.is_active:
        raise RecognitionError(404, "Сотрудник не найден")

    sender = user.employee
    reasons = allowed_reasons(sender, recipient)
    blocked = blocked_message(sender, recipient, await department_map(session))
    if reason is not None and reason not in {r.code for r in reasons}:
        errors["reason"] = (
            "Руководителю доступно одно основание"
            if is_direct_manager(sender, recipient)
            else "Выберите основание"
        )
    length = len((text_value or "").strip())
    remaining = max(settings.thanks_min_chars - length, 0)
    if remaining:
        errors["text"] = f"Опишите вклад подробнее: ещё {remaining} символов"
    return CheckResult(
        ok=not errors and blocked is None and reason is not None,
        recipient=recipient,
        reasons=reasons,
        blocked=blocked,
        errors=errors,
        remaining=remaining,
        source=source,
        ticket_id=ticket_id,
        coffee_pair_id=coffee_pair_id,
    )


async def compute_flags(session: AsyncSession, thanks: Thanks) -> list[dict]:
    """Отметки подозрительности. Пороги - в настройках, подбираются на пилоте."""
    settings = get_settings()
    flags: list[dict] = []
    alive = Thanks.status != "rejected"
    other = Thanks.id != thanks.id if thanks.id else true()

    mutual = await session.scalar(
        select(func.count()).where(
            Thanks.sender_id == thanks.recipient_id,
            Thanks.recipient_id == thanks.sender_id,
            Thanks.quarter == thanks.quarter,
            alive,
        )
    )
    if mutual:
        flags.append({"code": "mutual", "label": FLAG_LABELS["mutual"]})

    pair_count = await session.scalar(
        select(func.count()).where(
            Thanks.sender_id == thanks.sender_id,
            Thanks.recipient_id == thanks.recipient_id,
            Thanks.quarter == thanks.quarter,
            alive,
            other,
        )
    )
    if (pair_count or 0) >= settings.thanks_pair_limit:
        flags.append({"code": "pair_limit", "label": FLAG_LABELS["pair_limit"]})

    duplicate = await session.scalar(
        select(Thanks.id)
        .where(other, func.similarity(Thanks.text, thanks.text) >= settings.thanks_similarity)
        .limit(1)
    )
    template = any(
        fuzz.ratio(thanks.text.lower(), t.lower()) >= settings.thanks_similarity * 100 for t in TEMPLATES
    )
    if duplicate or template:
        flags.append({"code": "duplicate_text", "label": FLAG_LABELS["duplicate_text"]})

    day_start = (thanks.created_at or utcnow()).replace(hour=0, minute=0, second=0, microsecond=0)
    daily = await session.scalar(
        select(func.count()).where(
            Thanks.sender_id == thanks.sender_id,
            Thanks.created_at >= day_start,
            Thanks.created_at < day_start + timedelta(days=1),
            other,
        )
    )
    if (daily or 0) >= settings.thanks_daily_limit:
        flags.append({"code": "daily_limit", "label": FLAG_LABELS["daily_limit"]})
    return flags


def _add_flag(thanks: Thanks, code: str) -> None:
    if all(f["code"] != code for f in thanks.flags or []):
        thanks.flags = [*(thanks.flags or []), {"code": code, "label": FLAG_LABELS[code]}]


async def _flag_counterpart(session: AsyncSession, thanks: Thanks) -> None:
    """Взаимная благодарность отмечается у обеих сторон."""
    if not any(f["code"] == "mutual" for f in thanks.flags):
        return
    counterparts = (
        await session.scalars(
            select(Thanks).where(
                Thanks.sender_id == thanks.recipient_id,
                Thanks.recipient_id == thanks.sender_id,
                Thanks.quarter == thanks.quarter,
                Thanks.status.in_(("pending", "returned")),
            )
        )
    ).all()
    for row in counterparts:
        _add_flag(row, "mutual")


async def create_thanks(
    session: AsyncSession,
    user: CurrentUser,
    recipient_id: int | None,
    reason: str,
    text_value: str,
    ticket_id: int | None = None,
    coffee_pair_id: int | None = None,
) -> Thanks:
    check = await check_thanks(session, user, recipient_id, reason, text_value, ticket_id, coffee_pair_id)
    if check.blocked:
        raise RecognitionError(400, check.blocked)
    if check.errors:
        raise RecognitionError(422, "Проверьте форму", check.errors)
    assert check.recipient is not None
    now = utcnow()
    thanks = Thanks(
        sender_id=user.id,
        recipient_id=check.recipient.id,
        reason=reason,
        text=text_value.strip(),
        source=check.source,
        ticket_id=check.ticket_id,
        coffee_pair_id=check.coffee_pair_id,
        quarter=quarter_of(now),
        status="pending",
        flags=[],
        contribution_missing=False,
        clarification_requested=False,
        excluded_from_leaders=False,
        created_at=now,
    )
    thanks.flags = await compute_flags(session, thanks)
    session.add(thanks)
    await session.flush()
    await _flag_counterpart(session, thanks)
    await session.commit()
    return thanks


async def update_thanks(
    session: AsyncSession, user: CurrentUser, thanks_id: int, reason: str | None, text_value: str
) -> Thanks:
    """Отправитель правит благодарность после возврата HR или запроса уточнения руководителем."""
    thanks = await session.get(Thanks, thanks_id, with_for_update=True)
    if thanks is None or thanks.sender_id != user.id:
        raise RecognitionError(404, "Благодарность не найдена")
    if not editable(thanks):
        raise RecognitionError(400, "Благодарность можно изменить только после возврата на уточнение")
    new_reason = reason or thanks.reason
    check = await check_thanks(session, user, thanks.recipient_id, new_reason, text_value)
    # Возвращённая HR благодарность отправляется заново, поэтому правило департамента проверяется снова
    if thanks.status == "returned" and check.blocked:
        raise RecognitionError(400, check.blocked)
    if check.errors:
        raise RecognitionError(422, "Проверьте форму", check.errors)
    session.add(
        AuditLog(
            actor_id=user.id,
            action="thanks_edit",
            entity="thanks",
            entity_id=str(thanks.id),
            data={"status_before": thanks.status, "reason": thanks.reason, "text": thanks.text},
        )
    )
    thanks.reason = new_reason
    thanks.text = text_value.strip()
    thanks.contribution_missing = False
    thanks.clarification_requested = False
    # Новый текст снова проверяет HR, в том числе у уже согласованной благодарности
    thanks.status = "pending"
    thanks.flags = await compute_flags(session, thanks)
    await _flag_counterpart(session, thanks)
    await session.commit()
    return thanks


def editable(thanks: Thanks) -> bool:
    # Выданную по итогам квартала благодарность не правят: гранулы уже начислены
    return thanks.status == "returned" or (thanks.clarification_requested and thanks.status == "approved")


def can_edit(thanks: Thanks, user_id: int) -> bool:
    return thanks.sender_id == user_id and editable(thanks)


def to_out(thanks: Thanks, people: dict[int, Employee], viewer_id: int) -> ThanksOut:
    show_comment = thanks.sender_id == viewer_id and thanks.status in ("returned", "rejected")
    return ThanksOut(
        id=thanks.id,
        sender=employee_short(people[thanks.sender_id]),
        recipient=employee_short(people[thanks.recipient_id]),
        reason=thanks.reason,
        reason_label=ALL_REASONS.get(thanks.reason, thanks.reason),
        text=thanks.text,
        source=thanks.source,
        ticket_id=thanks.ticket_id,
        coffee_pair_id=thanks.coffee_pair_id,
        quarter=thanks.quarter,
        status=thanks.status,
        status_label=THANKS_STATUSES.get(thanks.status, thanks.status),
        hr_comment=thanks.hr_comment if show_comment else None,
        contribution_missing=thanks.contribution_missing,
        clarification_requested=thanks.clarification_requested,
        can_edit=can_edit(thanks, viewer_id),
        created_at=thanks.created_at,
        released_at=thanks.released_at,
    )


async def to_out_list(session: AsyncSession, rows: list[Thanks], viewer_id: int) -> list[ThanksOut]:
    people = await employees_map(session, {r.sender_id for r in rows} | {r.recipient_id for r in rows})
    return [to_out(r, people, viewer_id) for r in rows]


async def to_hr_list(session: AsyncSession, rows: list[Thanks], viewer_id: int) -> list[HrThanksOut]:
    people = await employees_map(session, {r.sender_id for r in rows} | {r.recipient_id for r in rows})
    departments = await department_map(session) if rows else {}
    result = []
    for r in rows:
        base = to_out(r, people, viewer_id).model_dump()
        base["hr_comment"] = r.hr_comment
        sender, recipient = people[r.sender_id], people[r.recipient_id]
        result.append(
            HrThanksOut(
                **base,
                flags=r.flags or [],
                same_department=same_department(sender, recipient, departments),
                sender_is_manager=is_direct_manager(sender, recipient),
            )
        )
    return result


async def my_thanks(
    session: AsyncSession, user: CurrentUser, direction: str, limit: int, offset: int
) -> tuple[list[Thanks], int]:
    """Отправленные - во всех статусах. Полученные - только выданные по итогам квартала."""
    if direction == "received":
        query = select(Thanks).where(Thanks.recipient_id == user.id, Thanks.status == "released")
    else:
        query = select(Thanks).where(Thanks.sender_id == user.id)
    total = await session.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = (await session.scalars(query.order_by(Thanks.created_at.desc()).limit(limit).offset(offset))).all()
    return list(rows), int(total)


async def feed(session: AsyncSession, limit: int, offset: int) -> tuple[list[Thanks], int]:
    """Лента признания: выданные благодарности; кто скрыл свои из ленты - не показываются."""
    hidden = select(UserSettings.employee_id).where(UserSettings.hide_from_feed.is_(True))
    query = select(Thanks).where(Thanks.status == "released", Thanks.recipient_id.not_in(hidden))
    total = await session.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = (
        await session.scalars(
            query.order_by(Thanks.released_at.desc().nulls_last(), Thanks.id.desc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    return list(rows), int(total)


# --- согласование HR ---


async def hr_queue(
    session: AsyncSession, status: str, flagged_only: bool, limit: int, offset: int
) -> tuple[list[Thanks], int]:
    query = select(Thanks).where(Thanks.status == status)
    if flagged_only:
        query = query.where(func.jsonb_array_length(Thanks.flags) > 0)
    total = await session.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = (
        await session.scalars(
            query.order_by(func.jsonb_array_length(Thanks.flags).desc(), Thanks.created_at)
            .limit(limit)
            .offset(offset)
        )
    ).all()
    return list(rows), int(total)


async def hr_decide(
    session: AsyncSession,
    hr: CurrentUser,
    thanks_id: int,
    action: str,
    comment: str | None,
    contribution_missing: bool = False,
) -> Thanks:
    thanks = await session.get(Thanks, thanks_id, with_for_update=True)
    if thanks is None:
        raise RecognitionError(404, "Благодарность не найдена")
    if thanks.status != "pending":
        raise RecognitionError(409, "Решение по благодарности уже принято")
    new_status = {"approve": "approved", "return": "returned", "reject": "rejected"}[action]
    thanks.status = new_status
    thanks.hr_comment = comment
    thanks.decided_by = hr.id
    thanks.decided_at = utcnow()
    if action == "approve":
        thanks.contribution_missing = contribution_missing
    session.add(
        AuditLog(
            actor_id=hr.id,
            action=f"thanks_{action}",
            entity="thanks",
            entity_id=str(thanks.id),
            data={"comment": comment, "flags": [f["code"] for f in thanks.flags or []]},
        )
    )
    notifications = []
    if action in ("return", "reject"):
        title = "Благодарность возвращена на уточнение" if action == "return" else "Благодарность отклонена"
        notifications.append(
            await notify(
                session,
                thanks.sender_id,
                "thanks",
                title,
                comment,
                url=f"/thanks/mine#{thanks.id}",
                payload={"thanks_id": thanks.id},
            )
        )
    await session.commit()
    await send_pending_push(session, notifications)
    return thanks


# --- гранулы ---


async def balance(session: AsyncSession, employee_id: int) -> int:
    value = await session.scalar(
        select(func.coalesce(func.sum(GrainLedger.amount), 0)).where(GrainLedger.employee_id == employee_id)
    )
    return int(value or 0)


async def ledger(
    session: AsyncSession, employee_id: int, limit: int, offset: int
) -> tuple[list[GrainLedger], int]:
    query = select(GrainLedger).where(GrainLedger.employee_id == employee_id)
    total = await session.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = (
        await session.scalars(
            query.order_by(GrainLedger.created_at.desc(), GrainLedger.id.desc()).limit(limit).offset(offset)
        )
    ).all()
    return list(rows), int(total)


async def manual_grant(
    session: AsyncSession, hr: CurrentUser, employee_id: int, amount: int, reason: str, comment: str | None
) -> GrainLedger:
    settings = get_settings()
    if reason not in settings.manual_grant_reason_list:
        raise RecognitionError(422, "Основание не из регламента", {"reason": "Выберите основание из списка"})
    if amount > settings.manual_grant_max:
        raise RecognitionError(
            422, f"Не больше {settings.manual_grant_max} гранул за раз", {"amount": "Слишком много"}
        )
    employee = await session.get(Employee, employee_id)
    if employee is None or not employee.is_active:
        raise RecognitionError(404, "Сотрудник не найден")
    row = GrainLedger(
        employee_id=employee_id, amount=amount, kind="manual", reason=reason, comment=comment, author_id=hr.id
    )
    session.add(row)
    await session.flush()
    # Каждое ручное начисление - в журнал с автором и датой
    session.add(
        AuditLog(
            actor_id=hr.id,
            action="grains_manual",
            entity="grain_ledger",
            entity_id=str(row.id),
            data={"employee_id": employee_id, "amount": amount, "reason": reason, "comment": comment},
        )
    )
    notification = await notify(
        session, employee_id, "grains", f"Вам начислено {amount} гранул", reason, url="/me/grains"
    )
    await session.commit()
    await send_pending_push(session, [notification])
    return row


async def manual_journal(session: AsyncSession, limit: int, offset: int) -> tuple[list[GrainLedger], int]:
    query = select(GrainLedger).where(GrainLedger.kind == "manual")
    total = await session.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = (
        await session.scalars(query.order_by(GrainLedger.created_at.desc()).limit(limit).offset(offset))
    ).all()
    return list(rows), int(total)


# --- итоги квартала ---


async def release_quarter(
    session: AsyncSession, quarter: str | None = None, actor_id: int | None = None
) -> dict:
    """Согласованные благодарности выдаются получателям, гранулы начисляются, получатели получают уведомление.

    Без quarter - все прошедшие кварталы. Повторный запуск не начисляет гранулы второй раз:
    статус уже released, а начисление за благодарность защищено уникальным индексом.
    actor_id - администратор HR при ручном закрытии: оно пишется в журнал.
    """
    settings = get_settings()
    condition = Thanks.quarter == quarter if quarter else Thanks.quarter < current_quarter()
    rows = (
        await session.scalars(
            select(Thanks).where(Thanks.status == "approved", condition).order_by(Thanks.id).with_for_update()
        )
    ).all()
    now = utcnow()
    credited = 0
    per_recipient: dict[int, int] = {}
    for thanks in rows:
        thanks.status = "released"
        thanks.released_at = now
        result = await session.execute(
            pg_insert(GrainLedger)
            .values(
                employee_id=thanks.recipient_id,
                amount=settings.grains_per_thanks,
                kind="thanks",
                reason=f"Благодарность за {quarter_label(thanks.quarter)}",
                ref_id=thanks.id,
                created_at=now,
            )
            .on_conflict_do_nothing(index_elements=["ref_id"], index_where=text("kind = 'thanks'"))
        )
        if result.rowcount:
            credited += 1
            per_recipient[thanks.recipient_id] = per_recipient.get(thanks.recipient_id, 0) + 1
    notifications = []
    for recipient_id, count in per_recipient.items():
        notifications.append(
            await notify(
                session,
                recipient_id,
                "quarter_results",
                f"Итоги квартала: вас поблагодарили {count} {times_word(count)}",
                f"Начислено {count * settings.grains_per_thanks} гранул",
                url="/me",
                payload={"count": count},
            )
        )
    if actor_id is not None:
        session.add(
            AuditLog(
                actor_id=actor_id,
                action="quarter_close",
                entity="quarter",
                entity_id=quarter,
                data={
                    "released": len(rows),
                    "credited": credited,
                    "recipients": len(per_recipient),
                    "early": quarter == current_quarter(),
                },
            )
        )
    await session.commit()
    await send_pending_push(session, notifications)
    log.info("quarter release %s: released=%s credited=%s", quarter or "<past>", len(rows), credited)
    return {"quarter": quarter, "released": len(rows), "credited": credited, "recipients": len(per_recipient)}


def times_word(count: int) -> str:
    return "раза" if count % 10 in (2, 3, 4) and count % 100 not in (12, 13, 14) else "раз"


# --- поиск коллег и профиль ---


async def search_employees(session: AsyncSession, user: CurrentUser, q: str, limit: int) -> list[Employee]:
    pattern = f"%{q.strip()}%"
    rows = (
        await session.scalars(
            select(Employee)
            .where(
                Employee.is_active.is_(True),
                Employee.id != user.id,
                or_(Employee.fio.ilike(pattern), func.similarity(Employee.fio, q) > 0.3),
            )
            .order_by(func.similarity(Employee.fio, q).desc(), Employee.fio)
            .limit(limit)
        )
    ).all()
    return list(rows)
