"""Кофе-встречи."""

import logging
import random
from datetime import UTC, date, datetime, timedelta, timezone

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from portal.clock import utcnow
from portal.config import get_settings
from portal.domain.coffee import Candidate
from portal.domain.mail import MailMessage
from portal.domain.user import CurrentUser
from portal.exceptions import RecognitionError
from portal.integrations.mail.provider import get_mail_sender
from portal.models import (
    ACTIVE_PAIR_STATUSES,
    COFFEE_STATUSES,
    CoffeeComplaint,
    CoffeeMessage,
    CoffeePair,
    CoffeeProfile,
    Employee,
    Notification,
    RoleAssignment,
)
from portal.schemas.coffee import (
    CoffeeCurrent,
    CoffeeMessageOut,
    CoffeePairOut,
    CoffeePartner,
    CoffeeProfileOut,
)
from portal.services.notifications import notify, send_pending_push
from portal.services.recognition import blocked_message, department_map, employee_short

log = logging.getLogger(__name__)

FREQUENCY_DAYS = {"biweekly": 14, "monthly": 28}
# Пара со встречей, назначенной позже этого срока, всё равно закрывается: участники получат новую
PAIR_LIFETIME_DAYS = 31
# Сколько дней после встречи пара ждёт ответа «Встреча состоялась?», даже если период уже закончился
MET_ANSWER_DAYS = 3
# Вопрос «Встреча состоялась?» - через час после начала встречи, а не во время неё
MET_ASK_DELAY = timedelta(hours=1)
# Ключ advisory-блокировки: подбор из планировщика, API и CLI идёт по одному
MATCH_LOCK_ID = 0x636F6666


# --- подбор пар (чистая логика, без БД) ---


def pair_up(
    candidates: list[Candidate], recent: set[frozenset[int]], rnd: random.Random
) -> tuple[list[tuple[Candidate, Candidate]], list[Candidate]]:
    """Участники перемешиваются, ждавшие с прошлого раза - первыми. Пара: разные подразделения,
    один формат (на площадке - одна площадка), без повторов за 6 месяцев."""
    pool = list(candidates)
    rnd.shuffle(pool)
    pool.sort(key=lambda c: not c.priority)
    pairs: list[tuple[Candidate, Candidate]] = []
    used: set[int] = set()
    for i, first in enumerate(pool):
        if first.employee_id in used:
            continue
        for second in pool[i + 1 :]:
            if second.employee_id in used:
                continue
            if first.format != second.format:
                continue
            # Очная встреча - только на одной площадке; площадка неизвестна - очную пару не составляем
            if first.format == "onsite" and (first.site is None or first.site != second.site):
                continue
            if first.department_id is not None and first.department_id == second.department_id:
                continue
            if frozenset((first.employee_id, second.employee_id)) in recent:
                continue
            pairs.append((first, second))
            used.update((first.employee_id, second.employee_id))
            break
    unmatched = [c for c in pool if c.employee_id not in used]
    return pairs, unmatched


def is_paused(profile: CoffeeProfile, today: date | None = None) -> bool:
    return profile.paused_until is not None and profile.paused_until >= (today or date.today())


def days_since(moment: datetime, now: datetime) -> int:
    """Календарные дни по UTC: время суток прошлого запуска не сдвигает срок на день."""
    return (now.astimezone(UTC).date() - moment.astimezone(UTC).date()).days


def pair_expired(pair: CoffeePair, period_days: int, now: datetime) -> bool:
    """Пара без времени встречи закрывается в конце периода. Назначенная встреча ждёт ответа
    «Встреча состоялась?» до конца периода и не меньше MET_ANSWER_DAYS дней после неё."""
    age = days_since(pair.created_at, now)
    if pair.status == "scheduled" and pair.meeting_at is not None:
        if pair.meeting_at > now:
            return age >= PAIR_LIFETIME_DAYS
        return age >= period_days and pair.meeting_at <= now - timedelta(days=MET_ANSWER_DAYS)
    return age >= period_days


async def _send_letters(letters: list[MailMessage]) -> None:
    # Письма уходят после commit: сбой почты не должен откатывать пары
    sender = get_mail_sender()
    for letter in letters:
        await sender.send(letter)


async def match(
    session: AsyncSession, now: datetime | None = None, seed: int | None = None, wait: bool = True
) -> dict:
    """Раз в период: участники без активной пары, у которых подошёл срок по частоте, получают пару.

    Параллельный запуск ждёт окончания текущего (wait=False - сразу 409) и видит уже созданные пары.
    """
    now = now or utcnow()
    settings = get_settings()
    # Блокировка транзакционная: снимается на commit в конце подбора
    if wait:
        await session.execute(select(func.pg_advisory_xact_lock(MATCH_LOCK_ID)))
    elif not await session.scalar(select(func.pg_try_advisory_xact_lock(MATCH_LOCK_ID))):
        raise RecognitionError(409, "Подбор пар уже выполняется")

    frequency = dict(
        (await session.execute(select(CoffeeProfile.employee_id, CoffeeProfile.frequency))).all()
    )

    def period_days(pair: CoffeePair) -> int:
        # Период пары - по более частому из двух участников
        return min(FREQUENCY_DAYS.get(frequency.get(e), 28) for e in (pair.employee_a, pair.employee_b))

    # FOR UPDATE: пара, которую участник в этот момент перевёл в scheduled или закрыл, перечитывается
    # после его commit и выпадает из выборки, а его ответ не затирается статусом expired
    active_rows = (
        await session.scalars(
            select(CoffeePair).where(CoffeePair.status.in_(ACTIVE_PAIR_STATUSES)).with_for_update()
        )
    ).all()
    expired_rows = [pair for pair in active_rows if pair_expired(pair, period_days(pair), now)]
    for pair in expired_rows:
        pair.status = "expired"
    await session.flush()

    profiles = (
        await session.scalars(
            select(CoffeeProfile)
            .join(Employee, Employee.id == CoffeeProfile.employee_id)
            .where(CoffeeProfile.enabled.is_(True), Employee.is_active.is_(True))
        )
    ).all()
    # Подразделение для пары - как в признании: уровень THANKS_DEPARTMENT_LEVEL, а не конкретный отдел.
    # Иначе коллеги из разных отделов одного департамента получат пару, но поблагодарить друг друга не смогут.
    departments = await department_map(session)
    candidates: list[Candidate] = []
    for profile in profiles:
        if is_paused(profile, now.date()):
            continue
        last = await session.scalar(
            select(CoffeePair)
            .where(
                or_(
                    CoffeePair.employee_a == profile.employee_id, CoffeePair.employee_b == profile.employee_id
                )
            )
            .order_by(CoffeePair.created_at.desc())
            .limit(1)
        )
        if last is not None and last.status in ACTIVE_PAIR_STATUSES:
            continue
        if last is not None and days_since(last.created_at, now) < FREQUENCY_DAYS.get(profile.frequency, 28):
            continue
        employee = await session.get(Employee, profile.employee_id)
        site = (employee.site or "").strip().casefold() if employee else ""
        department_id = employee.department_id if employee else None
        candidates.append(
            Candidate(
                profile.employee_id,
                departments.get(department_id, department_id) if department_id is not None else None,
                profile.format,
                profile.priority,
                site or None,
            )
        )

    since = now - timedelta(days=30 * settings.coffee_repeat_months)
    recent = {
        frozenset((a, b))
        for a, b in (
            await session.execute(
                select(CoffeePair.employee_a, CoffeePair.employee_b).where(CoffeePair.created_at >= since)
            )
        ).all()
    }
    pairs, unmatched = pair_up(candidates, recent, random.Random(seed))
    by_id = {p.employee_id: p for p in profiles}
    notifications = []
    letters: list[MailMessage] = []
    period = now.date().isoformat()
    for first, second in pairs:
        pair = CoffeePair(
            period=period,
            employee_a=first.employee_id,
            employee_b=second.employee_id,
            status="proposed",
            format=first.format,
            created_at=now,
            updated_at=now,
        )
        session.add(pair)
        await session.flush()
        for me, other in ((first, second), (second, first)):
            by_id[me.employee_id].priority = False
            partner = await session.get(Employee, other.employee_id)
            notifications.append(
                await notify(
                    session,
                    me.employee_id,
                    "coffee_pair",
                    "Новая пара для кофе",
                    f"{partner.fio if partner else 'Коллега'}: предложите время встречи",
                    url="/coffee",
                    payload={"pair_id": pair.id},
                )
            )
            employee = await session.get(Employee, me.employee_id)
            partner_name = partner.fio if partner else "коллега"
            if by_id[me.employee_id].channel == "email" and employee is not None and employee.email:
                letters.append(
                    MailMessage(
                        to=employee.email,
                        subject="Новая пара для кофе",
                        text=f"Ваша пара: {partner_name}. Предложите время встречи в портале",
                    )
                )
    for candidate in unmatched:
        by_id[candidate.employee_id].priority = True
    await session.commit()
    await send_pending_push(session, notifications)
    await _send_letters(letters)
    return {"pairs": len(pairs), "unmatched": len(unmatched), "expired": len(expired_rows)}


async def ask_met_followup(session: AsyncSession, now: datetime | None = None) -> dict:
    """После времени встречи обоим участникам - вопрос «Встреча состоялась?», один раз на встречу."""
    now = now or utcnow()
    # SKIP LOCKED: два экземпляра сервиса без Redis не отправят вопрос дважды
    rows = (
        await session.scalars(
            select(CoffeePair)
            .where(
                CoffeePair.status == "scheduled",
                CoffeePair.meeting_at <= now - MET_ASK_DELAY,
                CoffeePair.met_asked_at.is_(None),
            )
            .with_for_update(skip_locked=True)
        )
    ).all()
    notifications = []
    letters: list[MailMessage] = []
    for pair in rows:
        pair.met_asked_at = now
        for employee_id in (pair.employee_a, pair.employee_b):
            await _ask_met(session, pair, employee_id, notifications, letters)
    await session.commit()
    await send_pending_push(session, notifications)
    await _send_letters(letters)
    return {"asked": len(rows)}


async def _ask_met(
    session: AsyncSession,
    pair: CoffeePair,
    employee_id: int,
    notifications: list[Notification],
    letters: list[MailMessage],
) -> None:
    """Вопрос «Встреча состоялась?» участнику: уведомление, push и письмо при канале email."""
    partner = await session.get(Employee, pair.partner_of(employee_id))
    notifications.append(
        await notify(
            session,
            employee_id,
            "coffee_pair",
            "Встреча состоялась?",
            f"Отметьте, как прошла встреча с {partner.fio if partner else 'коллегой'}",
            url="/coffee",
            payload={"pair_id": pair.id, "ask_met": True},
        )
    )
    profile = await get_profile(session, employee_id)
    employee = await session.get(Employee, employee_id)
    partner_name = partner.fio if partner else "коллега"
    if profile is not None and profile.channel == "email" and employee is not None and employee.email:
        letters.append(
            MailMessage(
                to=employee.email,
                subject="Встреча состоялась?",
                text=f"Отметьте в портале, как прошла встреча с коллегой ({partner_name})",
            )
        )


# --- профиль участника ---


async def new_acquaintances(session: AsyncSession, employee_id: int) -> int:
    """«Новых знакомств: N» - разные коллеги из состоявшихся встреч."""
    rows = (
        await session.execute(
            select(CoffeePair.employee_a, CoffeePair.employee_b).where(
                CoffeePair.status == "done",
                or_(CoffeePair.employee_a == employee_id, CoffeePair.employee_b == employee_id),
            )
        )
    ).all()
    return len({b if a == employee_id else a for a, b in rows})


async def get_profile(session: AsyncSession, employee_id: int) -> CoffeeProfile | None:
    return await session.get(CoffeeProfile, employee_id)


async def profile_out(session: AsyncSession, user: CurrentUser) -> CoffeeProfileOut:
    profile = await get_profile(session, user.id)
    return CoffeeProfileOut(
        enabled=bool(profile and profile.enabled),
        frequency=profile.frequency if profile else "monthly",
        format=profile.format if profile else "online",
        interests=list(profile.interests or []) if profile else [],
        paused_until=profile.paused_until if profile else None,
        visibility=profile.visibility if profile else "all",
        channel=profile.channel if profile else "portal",
        new_acquaintances=await new_acquaintances(session, user.id),
    )


async def update_profile(session: AsyncSession, user: CurrentUser, data: dict) -> CoffeeProfileOut:
    """Участие включается только вручную."""
    profile = await get_profile(session, user.id)
    if profile is None:
        profile = CoffeeProfile(employee_id=user.id, priority=False)
        session.add(profile)
    data = dict(data)
    data["interests"] = [i.strip() for i in data.get("interests", []) if i.strip()][:20]
    for key, value in data.items():
        setattr(profile, key, value)
    await session.commit()
    return await profile_out(session, user)


# --- пара ---


async def active_pair(session: AsyncSession, employee_id: int) -> CoffeePair | None:
    return await session.scalar(
        select(CoffeePair)
        .where(
            or_(CoffeePair.employee_a == employee_id, CoffeePair.employee_b == employee_id),
            CoffeePair.status.in_(ACTIVE_PAIR_STATUSES),
        )
        .order_by(CoffeePair.created_at.desc())
        .limit(1)
    )


async def latest_pair(session: AsyncSession, employee_id: int) -> CoffeePair | None:
    """Активная пара или закрытая за последнюю неделю: состоявшаяся - чтобы показать «Поблагодарить
    коллегу», закрытая ответом коллеги - чтобы второй участник тоже ответил «Встреча состоялась?»."""
    pair = await active_pair(session, employee_id)
    if pair is not None:
        return pair
    waits_my_answer = or_(
        and_(CoffeePair.employee_a == employee_id, CoffeePair.met_a.is_(None), CoffeePair.met_b.is_not(None)),
        and_(CoffeePair.employee_b == employee_id, CoffeePair.met_b.is_(None), CoffeePair.met_a.is_not(None)),
    )
    return await session.scalar(
        select(CoffeePair)
        .where(
            or_(CoffeePair.employee_a == employee_id, CoffeePair.employee_b == employee_id),
            or_(CoffeePair.status == "done", and_(CoffeePair.status == "skipped", waits_my_answer)),
            CoffeePair.updated_at >= utcnow() - timedelta(days=7),
        )
        .order_by(CoffeePair.updated_at.desc())
        .limit(1)
    )


def my_answer(pair: CoffeePair, employee_id: int) -> bool | None:
    return pair.met_a if pair.employee_a == employee_id else pair.met_b


def can_answer(pair: CoffeePair, employee_id: int, complained: bool, now: datetime | None = None) -> bool:
    """«Встреча состоялась?» - после времени встречи, один ответ от каждого участника. Если коллега уже
    ответил и этим закрыл пару, второй отвечает позже; пару с жалобой поздний ответ не меняет."""
    if pair.meeting_at is None or pair.meeting_at > (now or utcnow()):
        return False
    if my_answer(pair, employee_id) is not None:
        return False
    if pair.status in ACTIVE_PAIR_STATUSES:
        return True
    partner_answered = my_answer(pair, pair.partner_of(employee_id)) is not None
    return pair.status in ("done", "skipped") and partner_answered and not complained


async def _complained(session: AsyncSession, pair_id: int) -> bool:
    return (
        await session.scalar(select(CoffeeComplaint.id).where(CoffeeComplaint.pair_id == pair_id).limit(1))
    ) is not None


async def pair_out(session: AsyncSession, pair: CoffeePair, employee_id: int) -> CoffeePairOut:
    partner = await session.get(Employee, pair.partner_of(employee_id))
    partner_profile = await get_profile(session, partner.id) if partner else None
    messages = await session.scalar(select(func.count()).where(CoffeeMessage.pair_id == pair.id)) or 0
    answer = my_answer(pair, employee_id)
    active = pair.status in ACTIVE_PAIR_STATUSES
    complained = not active and await _complained(session, pair.id)
    assert partner is not None
    can_thank = False
    if pair.status == "done":
        # Флаг совпадает с проверкой благодарности: пара из одного департамента (ФТ-30) её не даёт
        me = await session.get(Employee, employee_id)
        can_thank = me is not None and blocked_message(me, partner, await department_map(session)) is None
    return CoffeePairOut(
        id=pair.id,
        period=pair.period,
        status=pair.status,
        status_label=COFFEE_STATUSES.get(pair.status, pair.status),
        format=pair.format,
        partner=CoffeePartner(
            **employee_short(partner).model_dump(),
            interests=list(partner_profile.interests or []) if partner_profile else [],
        ),
        meeting_at=pair.meeting_at,
        proposed_by_me=pair.proposed_by == employee_id,
        can_message=active,
        ask_met=can_answer(pair, employee_id, complained),
        my_answer=answer,
        can_thank=can_thank,
        messages=int(messages),
    )


async def current(session: AsyncSession, user: CurrentUser) -> CoffeeCurrent:
    profile = await get_profile(session, user.id)
    enabled = bool(profile and profile.enabled)
    paused = bool(profile and is_paused(profile))
    pair = await latest_pair(session, user.id)
    view = await pair_out(session, pair, user.id) if pair else None
    if view is not None:
        if view.ask_met and view.status == "skipped":
            hint = "Коллега отметил, что встреча не состоялась. Если она была, ответьте «Да»"
        elif view.ask_met:
            hint = "Встреча состоялась? Отметьте результат"
        elif view.status == "proposed":
            hint = "Предложите время встречи"
        elif view.status == "done":
            hint = "Встреча состоялась. Поблагодарите коллегу, если было полезно"
        elif view.status == "skipped":
            hint = "Встреча не состоялась. Новая пара - в следующем периоде"
        else:
            hint = "Хорошей встречи!"
    elif not enabled:
        hint = "Познакомьтесь с коллегой из другого подразделения за чашкой кофе"
    elif paused:
        hint = "Участие на паузе"
    else:
        hint = "Подберём пару в ближайший период"
    return CoffeeCurrent(
        enabled=enabled,
        paused=paused,
        pair=view,
        new_acquaintances=await new_acquaintances(session, user.id),
        hint=hint,
    )


async def _own_pair(
    session: AsyncSession, user: CurrentUser, pair_id: int, active_only: bool = True, lock: bool = False
) -> CoffeePair:
    # lock - строка пары блокируется до commit, чтобы одновременные ответы не затёрли друг друга
    pair = await session.get(CoffeePair, pair_id, with_for_update=True if lock else None)
    # Писать и действовать можно только в своей паре
    if pair is None or not pair.has(user.id):
        raise RecognitionError(404, "Встреча не найдена")
    if active_only and pair.status not in ACTIVE_PAIR_STATUSES:
        raise RecognitionError(409, "Встреча уже завершена")
    return pair


def local_time(moment: datetime) -> str:
    """Время для уведомления по часовому поясу площадок (Пермь, Березники - UTC+5), а не в UTC."""
    hours = get_settings().display_utc_offset_hours
    local = moment.astimezone(timezone(timedelta(hours=hours)))
    return f"{local:%d.%m %H:%M} (UTC{hours:+d})"


async def propose_time(
    session: AsyncSession, user: CurrentUser, pair_id: int, meeting_at: datetime
) -> CoffeePair:
    pair = await _own_pair(session, user, pair_id, lock=True)
    if meeting_at.tzinfo is None:
        raise RecognitionError(422, "Укажите время с часовым поясом")
    meeting_at = meeting_at.astimezone(UTC)
    if meeting_at < utcnow() - timedelta(hours=1):
        raise RecognitionError(422, "Время встречи уже прошло")
    pair.meeting_at = meeting_at
    pair.proposed_by = user.id
    pair.status = "scheduled"
    # Новое время - новый вопрос «Встреча состоялась?» после него
    pair.met_asked_at = None
    notification = await notify(
        session,
        pair.partner_of(user.id),
        "coffee_pair",
        "Коллега предложил время кофе-встречи",
        f"{user.employee.fio}: {local_time(meeting_at)}",
        url="/coffee",
        payload={"pair_id": pair.id},
    )
    await session.commit()
    await send_pending_push(session, [notification])
    return pair


async def mark_met(session: AsyncSession, user: CurrentUser, pair_id: int, met: bool) -> CoffeePair:
    """«Встреча состоялась?» Отвечает каждый участник. Одного «да» достаточно: встреча состоялась,
    благодарность доступна обоим. Первое «нет» закрывает пару, но коллега ещё может ответить «да»."""
    pair = await _own_pair(session, user, pair_id, active_only=False, lock=True)
    if pair.status in ACTIVE_PAIR_STATUSES and (pair.meeting_at is None or pair.meeting_at > utcnow()):
        raise RecognitionError(409, "Ответить можно после времени встречи")
    if my_answer(pair, user.id) is not None:
        raise RecognitionError(409, "Вы уже ответили")
    if not can_answer(pair, user.id, await _complained(session, pair.id)):
        raise RecognitionError(409, "Встреча уже завершена")
    if pair.employee_a == user.id:
        pair.met_a = met
    else:
        pair.met_b = met
    pair.status = "done" if pair.met_a or pair.met_b else "skipped"
    # Ответили раньше фоновой рассылки: коллеге вопрос уходит сразу, иначе он о нём не узнает
    notifications: list[Notification] = []
    letters: list[MailMessage] = []
    if pair.met_asked_at is None and my_answer(pair, pair.partner_of(user.id)) is None:
        pair.met_asked_at = utcnow()
        await _ask_met(session, pair, pair.partner_of(user.id), notifications, letters)
    await session.commit()
    await send_pending_push(session, notifications)
    await _send_letters(letters)
    return pair


async def skip(session: AsyncSession, user: CurrentUser, pair_id: int) -> CoffeePair:
    pair = await _own_pair(session, user, pair_id, lock=True)
    pair.status = "skipped"
    notification = await notify(
        session,
        pair.partner_of(user.id),
        "coffee_pair",
        "Кофе-встреча пропущена",
        "Коллега пропустил встречу в этом периоде. Новая пара - в следующем.",
        url="/coffee",
    )
    await session.commit()
    await send_pending_push(session, [notification])
    return pair


async def complain(
    session: AsyncSession, user: CurrentUser, pair_id: int, text_value: str
) -> CoffeeComplaint:
    pair = await _own_pair(session, user, pair_id, active_only=False, lock=True)
    complaint = CoffeeComplaint(pair_id=pair.id, author_id=user.id, text=text_value.strip())
    session.add(complaint)
    if pair.status in ACTIVE_PAIR_STATUSES:
        pair.status = "skipped"
    await session.flush()
    hr_admins = (
        await session.scalars(select(RoleAssignment.employee_id).where(RoleAssignment.role == "hr_admin"))
    ).all()
    # Отдельного экрана жалоб в плане фронтенда нет: ведём в очередь HR
    notifications = [
        await notify(
            session,
            admin_id,
            "coffee_pair",
            "Жалоба по кофе-встрече",
            text_value[:200],
            url="/hr/queue",
            payload={"pair_id": pair.id, "complaint_id": complaint.id},
        )
        for admin_id in hr_admins
    ]
    await session.commit()
    await send_pending_push(session, notifications)
    return complaint


async def list_messages(session: AsyncSession, user: CurrentUser, pair_id: int) -> list[CoffeeMessageOut]:
    pair = await _own_pair(session, user, pair_id, active_only=False)
    rows = (
        await session.scalars(
            select(CoffeeMessage).where(CoffeeMessage.pair_id == pair.id).order_by(CoffeeMessage.created_at)
        )
    ).all()
    return [
        CoffeeMessageOut(
            id=m.id, sender_id=m.sender_id, mine=m.sender_id == user.id, text=m.text, created_at=m.created_at
        )
        for m in rows
    ]


async def post_message(
    session: AsyncSession, user: CurrentUser, pair_id: int, text_value: str
) -> CoffeeMessageOut:
    """Только своей паре и только в рамках встречи."""
    pair = await _own_pair(session, user, pair_id, active_only=True)
    message = CoffeeMessage(pair_id=pair.id, sender_id=user.id, text=text_value.strip())
    session.add(message)
    notification = await notify(
        session,
        pair.partner_of(user.id),
        "coffee_message",
        "Сообщение от пары по кофе",
        text_value[:120],
        url="/coffee",
        payload={"pair_id": pair.id},
    )
    await session.commit()
    await send_pending_push(session, [notification])
    return CoffeeMessageOut(
        id=message.id, sender_id=user.id, mine=True, text=message.text, created_at=message.created_at
    )


async def complaints(session: AsyncSession, limit: int, offset: int) -> tuple[list[CoffeeComplaint], int]:
    query = select(CoffeeComplaint)
    total = await session.scalar(select(func.count()).select_from(CoffeeComplaint)) or 0
    rows = (
        await session.scalars(query.order_by(CoffeeComplaint.created_at.desc()).limit(limit).offset(offset))
    ).all()
    return list(rows), int(total)
