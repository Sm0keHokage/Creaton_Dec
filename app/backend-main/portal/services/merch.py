"""Магазин мерча."""

import asyncio
import json
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from portal.domain.user import CurrentUser
from portal.exceptions import RecognitionError
from portal.models import (
    MERCH_STATUSES,
    AuditLog,
    Employee,
    GrainLedger,
    MerchItem,
    MerchOrder,
    RoleAssignment,
)
from portal.schemas.recognition import MerchItemOut, MerchOrderOut
from portal.services.notifications import notify, send_pending_push
from portal.services.recognition import balance, employee_short

SITES = ["Пермь", "Березники", "Москва", "Кирово-Чепецк"]

TRANSITIONS = {
    "placed": {"ready", "cancelled"},
    "ready": {"issued", "cancelled"},
    "issued": set(),
    "cancelled": set(),
}


def order_number(order_id: int) -> str:
    return f"M-{order_id:06d}"


def item_out(item: MerchItem, current_balance: int) -> MerchItemOut:
    return MerchItemOut(
        id=item.id,
        code=item.code,
        name=item.name,
        description=item.description,
        price=item.price,
        sizes=list(item.sizes or []),
        stock=item.stock,
        in_stock=item.stock > 0,
        image_url=item.image_url,
        affordable=current_balance >= item.price,
    )


def order_out(
    order: MerchOrder, item: MerchItem | None, employee: Employee | None = None, current_balance: int = 0
) -> MerchOrderOut:
    return MerchOrderOut(
        id=order.id,
        number=order_number(order.id),
        item=item_out(item, current_balance) if item else None,
        item_name=item.name if item else "",
        size=order.size,
        site=order.site,
        price=order.price,
        status=order.status,
        status_label=MERCH_STATUSES.get(order.status, order.status),
        employee=employee_short(employee) if employee else None,
        created_at=order.created_at,
        updated_at=order.updated_at,
    )


async def import_merch(
    session: AsyncSession, path: Path, set_stock: bool = False
) -> tuple[dict[str, MerchItem], dict]:
    """Товары из файла по коду: название, описание, цена, размеры, видимость.

    Остаток задаётся только новым товарам или при set_stock: иначе пересчитанный заказами остаток
    перезаписался бы. Заказы, гранулы и благодарности не трогаются. Коммит делает вызывающий код.
    """
    specs = json.loads(await asyncio.to_thread(path.read_text, encoding="utf-8"))
    items = {i.code: i for i in (await session.scalars(select(MerchItem))).all()}
    report = {"created": 0, "updated": 0, "unchanged": 0}
    for spec in specs:
        values = {
            "name": spec["name"],
            "description": spec.get("description"),
            "price": int(spec["price"]),
            "sizes": list(spec.get("sizes") or []),
            "is_active": bool(spec.get("is_active", True)),
        }
        row = items.get(spec["code"])
        if row is None:
            row = MerchItem(code=spec["code"], stock=int(spec.get("stock", 0)), **values)
            session.add(row)
            items[row.code] = row
            report["created"] += 1
            continue
        if set_stock and "stock" in spec:
            values["stock"] = int(spec["stock"])
        changed = {k: v for k, v in values.items() if getattr(row, k) != v}
        for key, value in changed.items():
            setattr(row, key, value)
        report["updated" if changed else "unchanged"] += 1
    await session.flush()
    return items, report


async def list_items(session: AsyncSession, limit: int, offset: int) -> tuple[list[MerchItem], int]:
    query = select(MerchItem).where(MerchItem.is_active.is_(True))
    total = await session.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = (
        await session.scalars(query.order_by(MerchItem.price, MerchItem.id).limit(limit).offset(offset))
    ).all()
    return list(rows), int(total)


async def place_order(
    session: AsyncSession, user: CurrentUser, item_id: int, size: str | None, site: str
) -> tuple[MerchOrder, MerchItem, int]:
    """Одна транзакция: блокируем сотрудника и товар -> проверяем баланс и наличие -> заказ -> списание ->
    остаток -> уведомление администратору мерча. Одновременные заказы не уводят баланс в минус."""
    if site not in SITES:
        raise RecognitionError(422, "Выберите площадку получения", {"site": "Нет такой площадки"})
    await session.execute(select(Employee.id).where(Employee.id == user.id).with_for_update())
    item = await session.scalar(select(MerchItem).where(MerchItem.id == item_id).with_for_update())
    if item is None or not item.is_active:
        raise RecognitionError(404, "Товар не найден")
    if item.sizes and size not in item.sizes:
        raise RecognitionError(422, "Выберите размер", {"size": "Нет такого размера"})
    if not item.sizes:
        size = None
    if item.stock <= 0:
        raise RecognitionError(409, "Товар закончился")
    current = await balance(session, user.id)
    if current < item.price:
        raise RecognitionError(409, f"Не хватает гранул: нужно {item.price}, на балансе {current}")

    order = MerchOrder(
        employee_id=user.id, item_id=item.id, size=size, site=site, price=item.price, status="placed"
    )
    session.add(order)
    await session.flush()
    session.add(
        GrainLedger(
            employee_id=user.id,
            amount=-item.price,
            kind="merch",
            reason=f"Заказ {order_number(order.id)}: {item.name}",
            ref_id=order.id,
        )
    )
    item.stock -= 1

    # Уведомление администраторам мерча: ФИО, подразделение, площадка, товар, размер, номер заказа
    admins = (
        await session.scalars(select(RoleAssignment.employee_id).where(RoleAssignment.role == "merch_admin"))
    ).all()
    employee = user.employee
    details = (
        f"{employee.fio}, {employee.department.name if employee.department else 'подразделение не указано'}; "
        f"площадка: {site}; товар: {item.name}" + (f", размер {size}" if size else "")
    )
    notifications = [
        await notify(
            session,
            admin_id,
            "merch_admin",
            f"Новый заказ мерча {order_number(order.id)}",
            details,
            url="/merch-admin",
            payload={"order_id": order.id},
        )
        for admin_id in admins
    ]
    await session.commit()
    await send_pending_push(session, notifications)
    return order, item, await balance(session, user.id)


async def my_orders(session: AsyncSession, user: CurrentUser) -> list[tuple[MerchOrder, MerchItem]]:
    rows = (
        await session.execute(
            select(MerchOrder, MerchItem)
            .join(MerchItem, MerchItem.id == MerchOrder.item_id)
            .where(MerchOrder.employee_id == user.id)
            .order_by(MerchOrder.created_at.desc())
        )
    ).all()
    return [(o, i) for o, i in rows]


async def admin_orders(session: AsyncSession, status: str | None, limit: int, offset: int):
    query = (
        select(MerchOrder, MerchItem, Employee)
        .join(MerchItem, MerchItem.id == MerchOrder.item_id)
        .join(Employee, Employee.id == MerchOrder.employee_id)
    )
    count_query = select(func.count()).select_from(MerchOrder)
    if status:
        query = query.where(MerchOrder.status == status)
        count_query = count_query.where(MerchOrder.status == status)
    total = await session.scalar(count_query) or 0
    rows = (
        await session.execute(query.order_by(MerchOrder.created_at.desc()).limit(limit).offset(offset))
    ).all()
    return [(o, i, e) for o, i, e in rows], int(total)


async def change_status(session: AsyncSession, admin: CurrentUser, order_id: int, status: str) -> MerchOrder:
    order = await session.scalar(select(MerchOrder).where(MerchOrder.id == order_id).with_for_update())
    if order is None:
        raise RecognitionError(404, "Заказ не найден")
    if status not in TRANSITIONS[order.status]:
        raise RecognitionError(
            409, f"Нельзя перевести заказ из «{MERCH_STATUSES[order.status]}» в «{MERCH_STATUSES[status]}»"
        )
    order.status = status
    item = await session.get(MerchItem, order.item_id)
    if status == "cancelled":
        # Отмена: гранулы возвращаются, товар - на склад
        session.add(
            GrainLedger(
                employee_id=order.employee_id,
                amount=order.price,
                kind="refund",
                reason=f"Отмена заказа {order_number(order.id)}",
                ref_id=order.id,
                author_id=admin.id,
            )
        )
        if item is not None:
            item.stock += 1
    session.add(
        AuditLog(
            actor_id=admin.id,
            action="merch_status",
            entity="merch_order",
            entity_id=str(order.id),
            data={"status": status},
        )
    )
    notification = await notify(
        session,
        order.employee_id,
        "merch_status",
        f"Заказ {order_number(order.id)}: {MERCH_STATUSES[status]}",
        item.name if item else None,
        url="/merch",
        payload={"order_id": order.id},
    )
    await session.commit()
    await send_pending_push(session, [notification])
    return order
