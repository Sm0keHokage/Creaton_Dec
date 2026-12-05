"""Признание: благодарности, лента, гранулы, очередь HR, профиль коллеги."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from portal.config import get_settings
from portal.db import get_session
from portal.dependencies import get_current_user, require_module, require_roles
from portal.domain.user import CurrentUser
from portal.exceptions import RecognitionError
from portal.models import CoffeeProfile, Employee, Thanks
from portal.schemas.common import Page
from portal.schemas.recognition import (
    EmployeeProfile,
    EmployeeShort,
    GrainsOut,
    HrDecision,
    HrReasonedDecision,
    HrThanksOut,
    LedgerOut,
    ManualGrantIn,
    ManualGrantOut,
    ProfileCoffee,
    QuarterCloseOut,
    QuarterThanks,
    ReasonOut,
    ThanksCheckIn,
    ThanksCheckOut,
    ThanksCreate,
    ThanksOut,
    ThanksReasonsOut,
    ThanksRecipientOut,
    ThanksUpdate,
)
from portal.services import leaders
from portal.services import recognition as svc

router = APIRouter(tags=["Признание"], dependencies=[Depends(require_module("recognition"))])
hr_only = require_roles("hr_admin")


def _error(exc: RecognitionError) -> HTTPException:
    detail = {"detail": exc.detail, "errors": exc.errors} if exc.errors else exc.detail
    return HTTPException(exc.status_code, detail)


async def _one(session: AsyncSession, thanks: Thanks, viewer_id: int) -> ThanksOut:
    return (await svc.to_out_list(session, [thanks], viewer_id))[0]


# --- благодарности ---


@router.post(
    "/thanks/check",
    response_model=ThanksCheckOut,
    summary="Проверка правил до отправки: департамент, основание, длина описания",
)
async def check(
    body: ThanksCheckIn,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    try:
        result = await svc.check_thanks(
            session, user, body.recipient_id, body.reason, body.text, body.ticket_id, body.coffee_pair_id
        )
    except RecognitionError as exc:
        raise _error(exc) from exc
    return svc.check_out(result)


@router.post(
    "/thanks",
    response_model=ThanksOut,
    status_code=201,
    summary="Отправить благодарность: статус «На согласовании»",
)
async def create(
    body: ThanksCreate,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    try:
        thanks = await svc.create_thanks(
            session, user, body.recipient_id, body.reason, body.text, body.ticket_id, body.coffee_pair_id
        )
    except RecognitionError as exc:
        raise _error(exc) from exc
    return await _one(session, thanks, user.id)


@router.patch(
    "/thanks/{thanks_id}",
    response_model=ThanksOut,
    summary="Исправить благодарность после возврата HR или запроса руководителя",
)
async def update(
    thanks_id: int,
    body: ThanksUpdate,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    try:
        thanks = await svc.update_thanks(session, user, thanks_id, body.reason, body.text)
    except RecognitionError as exc:
        raise _error(exc) from exc
    return await _one(session, thanks, user.id)


@router.get(
    "/thanks/mine",
    response_model=Page[ThanksOut],
    summary="Мои благодарности: отправленные во всех статусах, полученные - после итогов квартала",
)
async def mine(
    direction: Literal["sent", "received"] = "sent",
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    rows, total = await svc.my_thanks(session, user, direction, limit, offset)
    return Page[ThanksOut](
        items=await svc.to_out_list(session, rows, user.id), total=total, limit=limit, offset=offset
    )


@router.get("/thanks/reasons", response_model=ThanksReasonsOut, summary="Основания благодарности")
async def reasons(user: CurrentUser = Depends(get_current_user)):
    return ThanksReasonsOut(
        reasons=[ReasonOut(code=k, label=v) for k, v in svc.REASONS.items()],
        manager_reason=ReasonOut(code=svc.MANAGER_REASON[0], label=svc.MANAGER_REASON[1]),
        min_chars=get_settings().thanks_min_chars,
    )


@router.get(
    "/thanks/recipients",
    response_model=list[ThanksRecipientOut],
    summary="Кого можно поблагодарить: исполнители выполненных заявок сотрудника",
)
async def recipients(
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    return await svc.ticket_recipients(session, user)


@router.get("/feed", response_model=Page[ThanksOut], summary="Лента признания")
async def feed(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    rows, total = await svc.feed(session, limit, offset)
    return Page[ThanksOut](
        items=await svc.to_out_list(session, rows, user.id), total=total, limit=limit, offset=offset
    )


# --- гранулы ---


async def _ledger_out(session: AsyncSession, rows) -> list[LedgerOut]:
    authors = await svc.employees_map(session, {r.author_id for r in rows if r.author_id})
    return [
        LedgerOut(
            id=r.id,
            amount=r.amount,
            kind=r.kind,
            reason=r.reason,
            comment=r.comment,
            author=authors[r.author_id].fio if r.author_id in authors else None,
            created_at=r.created_at,
        )
        for r in rows
    ]


@router.get("/me/grains", response_model=GrainsOut, summary="Баланс гранул и история начислений и списаний")
async def my_grains(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    rows, total = await svc.ledger(session, user.id, limit, offset)
    return GrainsOut(
        balance=await svc.balance(session, user.id),
        history=Page[LedgerOut](
            items=await _ledger_out(session, rows), total=total, limit=limit, offset=offset
        ),
    )


# --- профиль коллеги и поиск ---


@router.get("/employees", response_model=list[EmployeeShort], summary="Поиск коллеги по ФИО")
async def employees(
    q: str = Query(..., min_length=2, max_length=100),
    limit: int = Query(10, ge=1, le=50),
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    return [svc.employee_short(e) for e in await svc.search_employees(session, user, q, limit)]


@router.get(
    "/employees/{employee_id}",
    response_model=EmployeeProfile,
    summary="Профиль: благодарности по кварталам, лидерство, баланс (только свой), знакомства",
)
async def profile(
    employee_id: int,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    employee = await session.get(Employee, employee_id)
    if employee is None or not employee.is_active:
        raise HTTPException(404, "Сотрудник не найден")
    is_me = employee.id == user.id
    rows = (
        await session.scalars(
            select(Thanks)
            .where(Thanks.recipient_id == employee.id, Thanks.status == "released")
            .order_by(Thanks.quarter.desc(), Thanks.released_at.desc())
        )
    ).all()
    items = await svc.to_out_list(session, list(rows), user.id)
    quarters: dict[str, list[ThanksOut]] = {}
    for item in items:
        quarters.setdefault(item.quarter, []).append(item)

    coffee = None
    if get_settings().module_coffee:
        from portal.services.coffee import new_acquaintances

        coffee_profile = await session.get(CoffeeProfile, employee.id)
        visible = is_me or (coffee_profile is not None and coffee_profile.visibility == "all")
        if visible:
            coffee = ProfileCoffee(
                participant=bool(coffee_profile and coffee_profile.enabled),
                new_acquaintances=await new_acquaintances(session, employee.id),
            )
    blocked = None
    if not is_me:
        blocked = svc.blocked_message(user.employee, employee, await svc.department_map(session))
    return EmployeeProfile(
        employee=svc.employee_short(employee),
        is_me=is_me,
        thanks_by_quarter=[QuarterThanks(quarter=q, count=len(v), items=v) for q, v in quarters.items()],
        leader=await leaders.leader_statuses(session, employee.id),
        balance=await svc.balance(session, employee.id) if is_me else None,
        coffee=coffee,
        can_thank=not is_me and blocked is None,
        thank_blocked_message=blocked,
    )


# --- администратор HR ---


@router.get(
    "/hr/thanks",
    response_model=Page[HrThanksOut],
    summary="Очередь согласования с отметками проверок: подозрительные сверху",
)
async def hr_queue(
    status: Literal["pending", "returned", "rejected", "approved", "released"] = "pending",
    flagged_only: bool = False,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: CurrentUser = Depends(hr_only),
    session: AsyncSession = Depends(get_session),
):
    rows, total = await svc.hr_queue(session, status, flagged_only, limit, offset)
    return Page[HrThanksOut](
        items=await svc.to_hr_list(session, rows, user.id), total=total, limit=limit, offset=offset
    )


async def _decide(session, user, thanks_id, action, comment, missing=False) -> HrThanksOut:
    try:
        thanks = await svc.hr_decide(session, user, thanks_id, action, comment, missing)
    except RecognitionError as exc:
        raise _error(exc) from exc
    return (await svc.to_hr_list(session, [thanks], user.id))[0]


@router.post("/hr/thanks/{thanks_id}/approve", response_model=HrThanksOut, summary="Согласовать")
async def approve(
    thanks_id: int,
    body: HrDecision,
    user: CurrentUser = Depends(hr_only),
    session: AsyncSession = Depends(get_session),
):
    return await _decide(session, user, thanks_id, "approve", body.comment, body.contribution_missing)


@router.post(
    "/hr/thanks/{thanks_id}/return",
    response_model=HrThanksOut,
    summary="Вернуть на уточнение с комментарием отправителю",
)
async def return_thanks(
    thanks_id: int,
    body: HrReasonedDecision,
    user: CurrentUser = Depends(hr_only),
    session: AsyncSession = Depends(get_session),
):
    return await _decide(session, user, thanks_id, "return", body.comment)


@router.post("/hr/thanks/{thanks_id}/reject", response_model=HrThanksOut, summary="Отклонить с причиной")
async def reject(
    thanks_id: int,
    body: HrReasonedDecision,
    user: CurrentUser = Depends(hr_only),
    session: AsyncSession = Depends(get_session),
):
    return await _decide(session, user, thanks_id, "reject", body.comment)


@router.get(
    "/hr/grains/reasons", response_model=list[str], summary="Основания ручного начисления по регламенту"
)
async def manual_reasons(user: CurrentUser = Depends(hr_only)):
    return get_settings().manual_grant_reason_list


async def _grant_out(session: AsyncSession, rows) -> list[ManualGrantOut]:
    people = await svc.employees_map(
        session, {r.employee_id for r in rows} | {r.author_id for r in rows if r.author_id}
    )
    return [
        ManualGrantOut(
            id=r.id,
            employee=svc.employee_short(people[r.employee_id]),
            amount=r.amount,
            reason=r.reason,
            comment=r.comment,
            author=people[r.author_id].fio if r.author_id in people else None,
            created_at=r.created_at,
        )
        for r in rows
    ]


@router.post(
    "/hr/grains/manual", response_model=ManualGrantOut, status_code=201, summary="Ручное начисление гранул"
)
async def manual_grant(
    body: ManualGrantIn, user: CurrentUser = Depends(hr_only), session: AsyncSession = Depends(get_session)
):
    try:
        row = await svc.manual_grant(session, user, body.employee_id, body.amount, body.reason, body.comment)
    except RecognitionError as exc:
        raise _error(exc) from exc
    return (await _grant_out(session, [row]))[0]


@router.get("/hr/grains/manual", response_model=Page[ManualGrantOut], summary="Журнал ручных начислений")
async def manual_journal(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: CurrentUser = Depends(hr_only),
    session: AsyncSession = Depends(get_session),
):
    rows, total = await svc.manual_journal(session, limit, offset)
    return Page[ManualGrantOut](
        items=await _grant_out(session, rows), total=total, limit=limit, offset=offset
    )


@router.post(
    "/hr/quarters/{quarter}/close",
    response_model=QuarterCloseOut,
    summary="Итоги квартала вручную: выдать согласованные благодарности и начислить гранулы",
)
async def close_quarter(
    quarter: str, user: CurrentUser = Depends(hr_only), session: AsyncSession = Depends(get_session)
):
    if len(quarter) != 7 or quarter[4:6] != "-Q" or quarter[-1] not in "1234" or not quarter[:4].isdigit():
        raise HTTPException(422, "Квартал в формате 2026-Q4")
    # Строки вида 2026-Q4 сравниваются в хронологическом порядке
    current = svc.current_quarter()
    if quarter > current:
        raise HTTPException(422, "Квартал ещё не начался")
    # ФТ-34: итоги подводятся после окончания квартала; досрочно - только на демо-стенде
    if quarter == current and get_settings().auth_mode != "demo":
        raise HTTPException(
            409, "Квартал ещё не закончился: итоги подводятся автоматически в первый день следующего"
        )
    return QuarterCloseOut(**await svc.release_quarter(session, quarter, actor_id=user.id))
