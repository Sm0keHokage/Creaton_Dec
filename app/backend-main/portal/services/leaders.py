"""Дашборд «Команда», «Вклад не описан», лидеры квартала и года."""

from collections import Counter

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from portal.clock import utcnow
from portal.config import get_settings
from portal.domain.user import CurrentUser
from portal.exceptions import RecognitionError
from portal.models import AuditLog, Employee, LeaderNomination, LeaderStatus, Thanks
from portal.schemas.recognition import (
    LeaderStatusOut,
    NominationOut,
    TeamDashboard,
    TeamMemberStat,
    TeamThanksOut,
    YearCandidate,
)
from portal.services.notifications import notify, send_pending_push
from portal.services.recognition import (
    ALL_REASONS,
    current_quarter,
    employee_short,
    employees_map,
    quarter_label,
    to_out,
)

COUNTED_STATUSES = ("approved", "released")


def leader_label(status: LeaderStatus) -> str:
    if status.kind == "year":
        return f"Лидер {status.period} года"
    return f"Лидер квартала: {quarter_label(status.period)}"


def leader_out(status: LeaderStatus) -> LeaderStatusOut:
    return LeaderStatusOut(kind=status.kind, period=status.period, label=leader_label(status))


async def team_members(session: AsyncSession, manager: CurrentUser) -> list[Employee]:
    """Команда руководителя: прямые подчинённые и его подразделение по оргструктуре."""
    conditions = [Employee.manager_id == manager.id]
    if manager.employee.department_id is not None:
        conditions.append(Employee.department_id == manager.employee.department_id)
    rows = (
        await session.scalars(
            select(Employee)
            .where(Employee.is_active.is_(True), Employee.id != manager.id, or_(*conditions))
            .order_by(Employee.fio)
        )
    ).all()
    return list(rows)


def require_manager(user: CurrentUser) -> None:
    if not user.is_manager:
        raise RecognitionError(403, "Дашборд «Команда» доступен только руководителю")


async def _team_thanks(session: AsyncSession, member_ids: set[int], quarter: str) -> list[Thanks]:
    if not member_ids:
        return []
    rows = (
        await session.scalars(
            select(Thanks)
            .where(
                Thanks.recipient_id.in_(member_ids),
                Thanks.quarter == quarter,
                Thanks.status.in_(COUNTED_STATUSES),
            )
            .order_by(Thanks.created_at.desc())
        )
    ).all()
    return list(rows)


async def nominations_out(session: AsyncSession, rows: list[LeaderNomination]) -> list[NominationOut]:
    people = await employees_map(
        session, {r.manager_id for r in rows} | {r.employee_id for r in rows} | {r.approver_id for r in rows}
    )
    return [
        NominationOut(
            id=r.id,
            quarter=r.quarter,
            manager=employee_short(people[r.manager_id]),
            employee=employee_short(people[r.employee_id]),
            justification=r.justification,
            status=r.status,
            approver=employee_short(people[r.approver_id]),
            comment=r.comment,
            created_at=r.created_at,
            decided_at=r.decided_at,
        )
        for r in rows
    ]


async def dashboard(session: AsyncSession, manager: CurrentUser, quarter: str | None) -> TeamDashboard:
    require_manager(manager)
    quarter = quarter or current_quarter()
    members = await team_members(session, manager)
    member_ids = {m.id for m in members}
    thanks = await _team_thanks(session, member_ids, quarter)
    people = await employees_map(session, {t.sender_id for t in thanks} | member_ids)

    statuses = (
        await session.scalars(
            select(LeaderStatus).where(LeaderStatus.employee_id.in_(list(member_ids) or [0]))
        )
    ).all()
    by_member: dict[int, list[LeaderStatus]] = {}
    for status in statuses:
        by_member.setdefault(status.employee_id, []).append(status)

    counts = Counter(t.recipient_id for t in thanks)
    counted = Counter(t.recipient_id for t in thanks if not t.excluded_from_leaders)
    stats = [
        TeamMemberStat(
            employee=employee_short(m),
            thanks=counts.get(m.id, 0),
            counted=counted.get(m.id, 0),
            leader=[leader_out(s) for s in by_member.get(m.id, [])],
        )
        for m in members
    ]
    stats.sort(key=lambda s: (-s.thanks, s.employee.fio))

    items = []
    for t in thanks:
        base = to_out(t, people, manager.id).model_dump()
        # «Вклад не описан»: отметка HR или слишком короткое описание после правок
        base["contribution_missing"] = (
            t.contribution_missing or len(t.text.strip()) < get_settings().thanks_min_chars
        )
        items.append(TeamThanksOut(**base, excluded_from_leaders=t.excluded_from_leaders))

    nominations = (
        await session.scalars(
            select(LeaderNomination)
            .where(LeaderNomination.manager_id == manager.id, LeaderNomination.quarter == quarter)
            .order_by(LeaderNomination.id)
        )
    ).all()
    return TeamDashboard(
        quarter=quarter,
        department=manager.department.name if manager.department else None,
        total=len(thanks),
        members=stats,
        by_reason=dict(Counter(ALL_REASONS.get(t.reason, t.reason) for t in thanks)),
        by_department=dict(
            Counter(
                (
                    people[t.sender_id].department.name
                    if people[t.sender_id].department
                    else "Без подразделения"
                )
                for t in thanks
            )
        ),
        items=items,
        nominations=await nominations_out(session, list(nominations)),
        leaders_limit=get_settings().leaders_per_quarter,
    )


async def team_thanks_count(session: AsyncSession, manager: CurrentUser) -> int:
    """Для карточки главной «Команда: N благодарностей за квартал»."""
    members = await team_members(session, manager)
    return len(await _team_thanks(session, {m.id for m in members}, current_quarter()))


async def _team_thanks_item(session: AsyncSession, manager: CurrentUser, thanks_id: int) -> Thanks:
    require_manager(manager)
    thanks = await session.get(Thanks, thanks_id)
    member_ids = {m.id for m in await team_members(session, manager)}
    if thanks is None or thanks.recipient_id not in member_ids or thanks.status not in COUNTED_STATUSES:
        raise RecognitionError(404, "Благодарность не найдена в вашей команде")
    return thanks


async def request_clarification(session: AsyncSession, manager: CurrentUser, thanks_id: int) -> Thanks:
    thanks = await _team_thanks_item(session, manager, thanks_id)
    thanks.clarification_requested = True
    notification = await notify(
        session,
        thanks.sender_id,
        "thanks",
        "Руководитель получателя просит уточнить вклад",
        f"{manager.employee.fio}: опишите, что сделал коллега и какой результат получился",
        url=f"/thanks/mine#{thanks.id}",
        payload={"thanks_id": thanks.id},
    )
    await session.commit()
    await send_pending_push(session, [notification])
    return thanks


async def set_excluded(session: AsyncSession, manager: CurrentUser, thanks_id: int, excluded: bool) -> Thanks:
    thanks = await _team_thanks_item(session, manager, thanks_id)
    thanks.excluded_from_leaders = excluded
    session.add(
        AuditLog(
            actor_id=manager.id,
            action="thanks_exclude",
            entity="thanks",
            entity_id=str(thanks.id),
            data={"excluded": excluded},
        )
    )
    await session.commit()
    return thanks


async def nominate(
    session: AsyncSession, manager: CurrentUser, quarter: str | None, nominations: list[tuple[int, str]]
) -> list[LeaderNomination]:
    """До 3 лидеров с обоснованием - на утверждение вышестоящему руководителю."""
    require_manager(manager)
    settings = get_settings()
    quarter = quarter or current_quarter()
    if len(nominations) > settings.leaders_per_quarter:
        raise RecognitionError(422, f"Не больше {settings.leaders_per_quarter} лидеров за квартал")
    if len({e for e, _ in nominations}) != len(nominations):
        raise RecognitionError(422, "Сотрудник указан дважды")
    approver_id = manager.employee.manager_id
    if approver_id is None:
        raise RecognitionError(400, "Нет вышестоящего руководителя для утверждения")
    member_ids = {m.id for m in await team_members(session, manager)}
    unknown = [e for e, _ in nominations if e not in member_ids]
    if unknown:
        raise RecognitionError(422, "Лидером можно выбрать только сотрудника своей команды")
    existing = (
        await session.scalars(
            select(LeaderNomination).where(
                LeaderNomination.manager_id == manager.id, LeaderNomination.quarter == quarter
            )
        )
    ).all()
    if any(n.status == "approved" for n in existing):
        raise RecognitionError(409, "Лидеры этого квартала уже утверждены")
    for row in existing:
        await session.delete(row)
    rows = [
        LeaderNomination(
            quarter=quarter,
            manager_id=manager.id,
            employee_id=employee_id,
            justification=justification,
            status="sent",
            approver_id=approver_id,
        )
        for employee_id, justification in nominations
    ]
    session.add_all(rows)
    notification = await notify(
        session,
        approver_id,
        "leaders",
        f"Выбор лидеров на утверждение: {quarter_label(quarter)}",
        f"{manager.employee.fio} предлагает {len(rows)} сотр.",
        url="/approvals/leaders",
    )
    await session.commit()
    await send_pending_push(session, [notification])
    return rows


async def my_nominations(
    session: AsyncSession, manager: CurrentUser, quarter: str | None
) -> list[LeaderNomination]:
    query = select(LeaderNomination).where(LeaderNomination.manager_id == manager.id)
    if quarter:
        query = query.where(LeaderNomination.quarter == quarter)
    return list((await session.scalars(query.order_by(LeaderNomination.created_at.desc()))).all())


async def approvals(session: AsyncSession, user: CurrentUser, status: str | None) -> list[LeaderNomination]:
    query = select(LeaderNomination).where(LeaderNomination.approver_id == user.id)
    if status:
        query = query.where(LeaderNomination.status == status)
    return list((await session.scalars(query.order_by(LeaderNomination.created_at.desc()))).all())


async def decide(
    session: AsyncSession, approver: CurrentUser, nomination_id: int, decision: str, comment: str | None
) -> LeaderNomination:
    """Руководство утверждает или возвращает выбор."""
    row = await session.get(LeaderNomination, nomination_id, with_for_update=True)
    if row is None or row.approver_id != approver.id:
        raise RecognitionError(404, "Выбор лидера не найден")
    if row.status != "sent":
        raise RecognitionError(409, "Решение уже принято")
    row.status = "approved" if decision == "approve" else "returned"
    row.comment = comment
    row.decided_at = utcnow()
    notifications = []
    if decision == "approve":
        exists = await session.scalar(
            select(LeaderStatus.id).where(
                LeaderStatus.employee_id == row.employee_id,
                LeaderStatus.kind == "quarter",
                LeaderStatus.period == row.quarter,
            )
        )
        if not exists:
            session.add(
                LeaderStatus(
                    employee_id=row.employee_id, kind="quarter", period=row.quarter, approved_by=approver.id
                )
            )
        notifications.append(
            await notify(
                session,
                row.employee_id,
                "leaders",
                f"Вы - лидер квартала: {quarter_label(row.quarter)}",
                row.justification,
                url="/me",
            )
        )
    notifications.append(
        await notify(
            session,
            row.manager_id,
            "leaders",
            "Выбор лидера утверждён" if decision == "approve" else "Выбор лидера возвращён",
            comment,
            url="/team",
        )
    )
    session.add(
        AuditLog(
            actor_id=approver.id,
            action=f"leader_{decision}",
            entity="leader_nomination",
            entity_id=str(row.id),
            data={"comment": comment},
        )
    )
    await session.commit()
    await send_pending_push(session, notifications)
    return row


async def year_candidates(session: AsyncSession, approver: CurrentUser, year: int) -> list[YearCandidate]:
    """Кандидаты в лидеры года: лидеры кварталов этого года, которых утвердил этот руководитель."""
    rows = (
        await session.scalars(
            select(LeaderNomination).where(
                LeaderNomination.approver_id == approver.id,
                LeaderNomination.status == "approved",
                LeaderNomination.quarter.like(f"{year}-Q%"),
            )
        )
    ).all()
    quarters: dict[int, list[str]] = {}
    for row in rows:
        quarters.setdefault(row.employee_id, []).append(row.quarter)
    people = await employees_map(session, set(quarters))
    year_leaders = set(
        (
            await session.scalars(
                select(LeaderStatus.employee_id).where(
                    LeaderStatus.kind == "year", LeaderStatus.period == str(year)
                )
            )
        ).all()
    )
    return [
        YearCandidate(
            employee=employee_short(people[e]), quarters=sorted(q), is_year_leader=e in year_leaders
        )
        for e, q in sorted(quarters.items(), key=lambda item: people[item[0]].fio)
    ]


async def choose_year_leaders(
    session: AsyncSession, approver: CurrentUser, year: int, employee_ids: list[int]
) -> list[YearCandidate]:
    candidates = {c.employee.id for c in await year_candidates(session, approver, year)}
    unknown = set(employee_ids) - candidates
    if unknown:
        raise RecognitionError(422, "Лидера года выбирают из лидеров кварталов этого года")
    notifications = []
    for employee_id in employee_ids:
        exists = await session.scalar(
            select(LeaderStatus.id).where(
                LeaderStatus.employee_id == employee_id,
                LeaderStatus.kind == "year",
                LeaderStatus.period == str(year),
            )
        )
        if exists:
            continue
        session.add(
            LeaderStatus(employee_id=employee_id, kind="year", period=str(year), approved_by=approver.id)
        )
        notifications.append(
            await notify(session, employee_id, "leaders", f"Вы - лидер {year} года", None, url="/me")
        )
    session.add(
        AuditLog(
            actor_id=approver.id,
            action="year_leaders",
            entity="leader_status",
            entity_id=str(year),
            data={"employee_ids": employee_ids},
        )
    )
    await session.commit()
    await send_pending_push(session, notifications)
    return await year_candidates(session, approver, year)


async def leader_statuses(session: AsyncSession, employee_id: int) -> list[LeaderStatusOut]:
    rows = (
        await session.scalars(
            select(LeaderStatus)
            .where(LeaderStatus.employee_id == employee_id)
            .order_by(LeaderStatus.period.desc())
        )
    ).all()
    return [leader_out(r) for r in rows]
