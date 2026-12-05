"""Магазин мерча и рабочее место администратора мерча."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from portal.db import get_session
from portal.dependencies import get_current_user, require_module, require_roles
from portal.domain.user import CurrentUser
from portal.exceptions import RecognitionError
from portal.models import Employee, MerchItem
from portal.schemas.common import Page
from portal.schemas.recognition import (
    MerchOrderCreated,
    MerchOrderIn,
    MerchOrderOut,
    MerchPage,
    MerchStatusIn,
)
from portal.services import merch as svc
from portal.services.recognition import balance

router = APIRouter(tags=["Мерч"], dependencies=[Depends(require_module("recognition"))])
merch_admin = require_roles("merch_admin")


def _error(exc: RecognitionError) -> HTTPException:
    detail = {"detail": exc.detail, "errors": exc.errors} if exc.errors else exc.detail
    return HTTPException(exc.status_code, detail)


@router.get("/merch", response_model=MerchPage, summary="Товары с ценой в гранулах и наличием")
async def items(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    rows, total = await svc.list_items(session, limit, offset)
    current = await balance(session, user.id)
    return MerchPage(
        items=[svc.item_out(i, current) for i in rows],
        total=total,
        limit=limit,
        offset=offset,
        balance=current,
        sites=svc.SITES,
    )


@router.post(
    "/merch/orders",
    response_model=MerchOrderCreated,
    status_code=201,
    summary="Заказ: размер и площадка, списание с баланса, уведомление администратору мерча",
)
async def order(
    body: MerchOrderIn,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    try:
        row, item, current = await svc.place_order(session, user, body.item_id, body.size, body.site)
    except RecognitionError as exc:
        raise _error(exc) from exc
    return MerchOrderCreated(
        order=svc.order_out(row, item, current_balance=current),
        balance=current,
        message=f"Заказ {svc.order_number(row.id)} оформлен",
    )


@router.get("/merch/orders", response_model=list[MerchOrderOut], summary="Мои заказы")
async def my_orders(
    user: CurrentUser = Depends(get_current_user), session: AsyncSession = Depends(get_session)
):
    current = await balance(session, user.id)
    return [svc.order_out(o, i, current_balance=current) for o, i in await svc.my_orders(session, user)]


@router.get("/merch-admin/orders", response_model=Page[MerchOrderOut], summary="Заказы для выдачи")
async def admin_orders(
    status: Literal["placed", "ready", "issued", "cancelled"] | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: CurrentUser = Depends(merch_admin),
    session: AsyncSession = Depends(get_session),
):
    rows, total = await svc.admin_orders(session, status, limit, offset)
    return Page[MerchOrderOut](
        items=[svc.order_out(o, i, e) for o, i, e in rows], total=total, limit=limit, offset=offset
    )


@router.patch(
    "/merch-admin/orders/{order_id}",
    response_model=MerchOrderOut,
    summary="Статус заказа: готов к выдаче, выдан, отменён (с возвратом гранул)",
)
async def change_status(
    order_id: int,
    body: MerchStatusIn,
    user: CurrentUser = Depends(merch_admin),
    session: AsyncSession = Depends(get_session),
):
    try:
        row = await svc.change_status(session, user, order_id, body.status)
    except RecognitionError as exc:
        raise _error(exc) from exc
    item = await session.get(MerchItem, row.item_id)
    employee = await session.get(Employee, row.employee_id)
    return svc.order_out(row, item, employee)
