"""Кофе-встречи."""

import logging
import random
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from portal.config import get_settings
from portal.models import (
    ACTIVE_PAIR_STATUSES,
    COFFEE_STATUSES,
    CoffeeComplaint,
    CoffeeMessage,
    CoffeePair,
    CoffeeProfile,
    Employee,
    RoleAssignment,
    utcnow,
)
from portal.schemas.coffee import (
    CoffeeCurrent,
    CoffeeMessageOut,
    CoffeePairOut,
    CoffeePartner,
    CoffeeProfileOut,
)
from portal.services.notifications import notify, send_pending_push
from portal.services.profile import CurrentUser
from portal.services.recognition import RecognitionError, employee_short

log = logging.getLogger(__name__)

FREQUENCY_DAYS = {"biweekly": 14, "monthly": 28}
# Пара, которая не встретилась за месяц, закрывается, чтобы участник получил новую
PAIR_LIFETIME_DAYS = 31


# --- подбор пар (чистая логика, без БД) ---


@dataclass(frozen=True)
class Candidate:
    employee_id: int
    department_id: int | None
    format: str
    priority: bool


def pair_up(
    candidates: list[Candidate], recent: set[frozenset[int]], rnd: random.Random
) -> tuple[list[tuple[Candidate, Candidate]], list[Candidate]]:
    """Участники перемешиваются, ждавшие с прошлого раза - первыми. Пара: разные подразделения,
    один формат, без повторов за 6 месяцев."""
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


async def match(session: AsyncSession, now: datetime | None = None, seed: int | None = None) -> dict:
    """Раз в период: участники без активной пары, у которых подошёл срок по частоте, получают пару."""
    now = now or utcnow()
    settings = get_settings()
    expired_rows = (
        await session.scalars(
            select(CoffeePair).where(
                CoffeePair.status.in_(ACTIVE_PAIR_STATUSES),
                CoffeePair.created_at < now - timedelta(days=PAIR_LIFETIME_DAYS),
            )
        )
    ).all()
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
        if last is not None and last.created_at > now - timedelta(
            days=FREQUENCY_DAYS.get(profile.frequency, 28)
        ):
            continue
        employee = await session.get(Employee, profile.employee_id)
        candidates.append(
            Candidate(
                profile.employee_id,
                employee.department_id if employee else None,
                profile.format,
                profile.priority,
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
            if by_id[me.employee_id].channel == "email":
                log.info("coffee pair email (stub) to employee %s", me.employee_id)
    for candidate in unmatched:
        by_id[candidate.employee_id].priority = True
    await session.commit()
    await send_pending_push(session, notifications)
    return {"pairs": len(pairs), "unmatched": len(unmatched), "expired": len(expired_rows)}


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
    """Активная пара или последняя состоявшаяся за неделю - чтобы показать «Поблагодарить коллегу»."""
    pair = await active_pair(session, employee_id)
    if pair is not None:
        return pair
    return await session.scalar(
        select(CoffeePair)
        .where(
            or_(CoffeePair.employee_a == employee_id, CoffeePair.employee_b == employee_id),
            CoffeePair.status == "done",
            CoffeePair.updated_at >= utcnow() - timedelta(days=7),
        )
        .order_by(CoffeePair.updated_at.desc())
        .limit(1)
    )


def my_answer(pair: CoffeePair, employee_id: int) -> bool | None:
    return pair.met_a if pair.employee_a == employee_id else pair.met_b


async def pair_out(session: AsyncSession, pair: CoffeePair, employee_id: int) -> CoffeePairOut:
    partner = await session.get(Employee, pair.partner_of(employee_id))
    partner_profile = await get_profile(session, partner.id) if partner else None
    messages = await session.scalar(select(func.count()).where(CoffeeMessage.pair_id == pair.id)) or 0
    answer = my_answer(pair, employee_id)
    active = pair.status in ACTIVE_PAIR_STATUSES
    meeting_passed = pair.meeting_at is not None and pair.meeting_at <= utcnow()
    assert partner is not None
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
        ask_met=active and meeting_passed and answer is None,
        my_answer=answer,
        can_thank=pair.status == "done",
        messages=int(messages),
    )


async def current(session: AsyncSession, user: CurrentUser) -> CoffeeCurrent:
    profile = await get_profile(session, user.id)
    enabled = bool(profile and profile.enabled)
    paused = bool(profile and is_paused(profile))
    pair = await latest_pair(session, user.id)
    if pair is not None:
        hint = "Предложите время встречи" if pair.status == "proposed" else "Хорошей встречи!"
        if pair.status == "done":
            hint = "Встреча состоялась. Поблагодарите коллегу, если было полезно"
    elif not enabled:
        hint = "Познакомьтесь с коллегой из другого подразделения за чашкой кофе"
    elif paused:
        hint = "Участие на паузе"
    else:
        hint = "Подберём пару в ближайший период"
    return CoffeeCurrent(
        enabled=enabled,
        paused=paused,
        pair=await pair_out(session, pair, user.id) if pair else None,
        new_acquaintances=await new_acquaintances(session, user.id),
        hint=hint,
    )


async def _own_pair(
    session: AsyncSession, user: CurrentUser, pair_id: int, active_only: bool = True
) -> CoffeePair:
    pair = await session.get(CoffeePair, pair_id)
    # Писать и действовать можно только в своей паре
    if pair is None or not pair.has(user.id):
        raise RecognitionError(404, "Встреча не найдена")
    if active_only and pair.status not in ACTIVE_PAIR_STATUSES:
        raise RecognitionError(409, "Встреча уже завершена")
    return pair


async def propose_time(
    session: AsyncSession, user: CurrentUser, pair_id: int, meeting_at: datetime
) -> CoffeePair:
    pair = await _own_pair(session, user, pair_id)
    if meeting_at < utcnow() - timedelta(hours=1):
        raise RecognitionError(422, "Время встречи уже прошло")
    pair.meeting_at = meeting_at
    pair.proposed_by = user.id
    pair.status = "scheduled"
    notification = await notify(
        session,
        pair.partner_of(user.id),
        "coffee_pair",
        "Коллега предложил время кофе-встречи",
        f"{user.employee.fio}: {meeting_at:%d.%m %H:%M} (UTC)",
        url="/coffee",
        payload={"pair_id": pair.id},
    )
    await session.commit()
    await send_pending_push(session, [notification])
    return pair


async def mark_met(session: AsyncSession, user: CurrentUser, pair_id: int, met: bool) -> CoffeePair:
    """«Встреча состоялась?» После «да» доступна благодарность коллеге."""
    pair = await _own_pair(session, user, pair_id)
    if pair.employee_a == user.id:
        pair.met_a = met
    else:
        pair.met_b = met
    pair.status = "done" if met else "skipped"
    await session.commit()
    return pair


async def skip(session: AsyncSession, user: CurrentUser, pair_id: int) -> CoffeePair:
    pair = await _own_pair(session, user, pair_id)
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
    pair = await _own_pair(session, user, pair_id, active_only=False)
    complaint = CoffeeComplaint(pair_id=pair.id, author_id=user.id, text=text_value.strip())
    session.add(complaint)
    if pair.status in ACTIVE_PAIR_STATUSES:
        pair.status = "skipped"
    hr_admins = (
        await session.scalars(select(RoleAssignment.employee_id).where(RoleAssignment.role == "hr_admin"))
    ).all()
    notifications = [
        await notify(
            session,
            admin_id,
            "coffee_pair",
            "Жалоба по кофе-встрече",
            text_value[:200],
            url="/hr/coffee-complaints",
            payload={"pair_id": pair.id},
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
