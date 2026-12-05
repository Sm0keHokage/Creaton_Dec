from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from portal.domain.user import CurrentUser
from portal.models import Employee, RoleAssignment, UserSettings

NOTIFICATION_TYPES = {
    "ticket_status": "Смена этапа заявки",
    "data_request": "Заявка ждёт вашего ответа",
    "ticket_created": "Заявка зарегистрирована",
    "thanks": "Решение по моей благодарности",
    "quarter_results": "Итоги квартала и гранулы",
    "grains": "Начисление гранул",
    "merch_status": "Статус заказа мерча",
    "merch_admin": "Новый заказ мерча (администратору)",
    "leaders": "Лидеры квартала и года",
    "coffee_pair": "Новая пара для кофе",
    "coffee_message": "Сообщения в паре кофе-встречи",
}
DEFAULT_PREFS = {key: True for key in NOTIFICATION_TYPES}


async def load_user(session: AsyncSession, employee_id: int) -> CurrentUser | None:
    employee = await session.get(Employee, employee_id)
    if employee is None or not employee.is_active:
        return None
    roles = set(
        (
            await session.scalars(
                select(RoleAssignment.role).where(RoleAssignment.employee_id == employee.id)
            )
        ).all()
    )
    is_manager = bool(
        await session.scalar(
            select(exists().where(Employee.manager_id == employee.id, Employee.is_active.is_(True)))
        )
    )
    return CurrentUser(employee=employee, roles=roles, is_manager=is_manager)


async def get_settings_row(session: AsyncSession, employee_id: int) -> UserSettings:
    row = await session.get(UserSettings, employee_id)
    if row is None:
        row = UserSettings(
            employee_id=employee_id,
            hide_from_feed=False,
            onboarding_done=False,
            hidden_cards=[],
            notification_prefs=dict(DEFAULT_PREFS),
        )
        session.add(row)
        await session.flush()
    return row


def notification_prefs(row: UserSettings) -> dict[str, bool]:
    prefs = dict(DEFAULT_PREFS)
    prefs.update({k: bool(v) for k, v in (row.notification_prefs or {}).items() if k in NOTIFICATION_TYPES})
    return prefs
