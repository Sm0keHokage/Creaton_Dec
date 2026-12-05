"""Дашборд «Команда» руководителя, выбор и утверждение лидеров квартала и года."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from portal.db import get_session
from portal.dependencies import get_current_user, require_module
from portal.domain.user import CurrentUser
from portal.exceptions import RecognitionError
from portal.schemas.common import OkResponse
from portal.schemas.recognition import (
    ApprovalIn,
    NominationOut,
    NominationsIn,
    TeamDashboard,
    YearCandidate,
    YearLeadersIn,
)
from portal.services import leaders as svc

router = APIRouter(tags=["Команда и лидеры"], dependencies=[Depends(require_module("recognition"))])

QUARTER = r"^\d{4}-Q[1-4]$"


def _error(exc: RecognitionError) -> HTTPException:
    detail = {"detail": exc.detail, "errors": exc.errors} if exc.errors else exc.detail
    return HTTPException(exc.status_code, detail)


@router.get(
    "/team/dashboard",
    response_model=TeamDashboard,
    summary="Благодарности команды за квартал: по сотрудникам, основаниям, подразделениям",
)
async def dashboard(
    quarter: str | None = Query(None, pattern=QUARTER),
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    try:
        return await svc.dashboard(session, user, quarter)
    except RecognitionError as exc:
        raise _error(exc) from exc


@router.post(
    "/team/thanks/{thanks_id}/request-clarification",
    response_model=OkResponse,
    summary="«Вклад не описан»: запросить уточнение у отправителя",
)
async def request_clarification(
    thanks_id: int,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    try:
        await svc.request_clarification(session, user, thanks_id)
    except RecognitionError as exc:
        raise _error(exc) from exc
    return OkResponse()


@router.post(
    "/team/thanks/{thanks_id}/exclude",
    response_model=OkResponse,
    summary="«Не учитывать при выборе лидеров» (excluded=false - вернуть)",
)
async def exclude(
    thanks_id: int,
    excluded: bool = True,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    try:
        await svc.set_excluded(session, user, thanks_id, excluded)
    except RecognitionError as exc:
        raise _error(exc) from exc
    return OkResponse()


@router.get("/team/leaders", response_model=list[NominationOut], summary="Мои выборы лидеров")
async def my_nominations(
    quarter: str | None = Query(None, pattern=QUARTER),
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    return await svc.nominations_out(session, await svc.my_nominations(session, user, quarter))


@router.post(
    "/team/leaders",
    response_model=list[NominationOut],
    status_code=201,
    summary="До 3 лидеров квартала с обоснованием - на утверждение вышестоящему руководителю",
)
async def nominate(
    body: NominationsIn,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    try:
        rows = await svc.nominate(
            session, user, body.quarter, [(n.employee_id, n.justification) for n in body.nominations]
        )
    except RecognitionError as exc:
        raise _error(exc) from exc
    return await svc.nominations_out(session, rows)


@router.get(
    "/approvals/leaders", response_model=list[NominationOut], summary="Выборы лидеров на моё утверждение"
)
async def approvals(
    status: Literal["sent", "approved", "returned"] | None = "sent",
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    return await svc.nominations_out(session, await svc.approvals(session, user, status))


@router.post(
    "/approvals/leaders/{nomination_id}",
    response_model=list[NominationOut],
    summary="Утвердить или вернуть выбор лидера",
)
async def decide(
    nomination_id: int,
    body: ApprovalIn,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    try:
        row = await svc.decide(session, user, nomination_id, body.decision, body.comment)
    except RecognitionError as exc:
        raise _error(exc) from exc
    return await svc.nominations_out(session, [row])


@router.get(
    "/approvals/year-candidates",
    response_model=list[YearCandidate],
    summary="Кандидаты в лидеры года: утверждённые лидеры кварталов",
)
async def year_candidates(
    year: int = Query(..., ge=2020, le=2100),
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    return await svc.year_candidates(session, user, year)


@router.post("/approvals/year-leaders", response_model=list[YearCandidate], summary="Выбрать лидеров года")
async def year_leaders(
    body: YearLeadersIn,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    try:
        return await svc.choose_year_leaders(session, user, body.year, body.employee_ids)
    except RecognitionError as exc:
        raise _error(exc) from exc
