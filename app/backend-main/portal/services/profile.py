from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from portal.models import Department, Employee, RoleAssignment, UserSettings
from portal.seed.catalog_structure import BUSINESS_UNITS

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


@dataclass
class CurrentUser:
    employee: Employee
    roles: set[str] = field(default_factory=set)
    is_manager: bool = False

    @property
    def id(self) -> int:
        return self.employee.id

    @property
    def department(self) -> Department | None:
        return self.employee.department

    @property
    def is_finance_function(self) -> bool:
        return bool(self.department and self.department.is_finance_function)

    def tenure_days(self, today: date | None = None) -> int | None:
        if self.employee.hire_date is None:
            return None
        return ((today or date.today()) - self.employee.hire_date).days

    def is_newbie(self, today: date | None = None) -> bool:
        """Стаж менее 3 месяцев."""
        days = self.tenure_days(today)
        return days is not None and days < 92

    def profile_values(self) -> dict[str, str | None]:
        """Поля, которые подставляются в заявку из профиля."""
        e = self.employee
        return {
            "fio": e.fio,
            "phone": e.phone,
            "email": e.email,
            "department": self.department.name if self.department else None,
            "business_unit": e.business_unit,
            "business_unit_name": BUSINESS_UNITS.get(e.business_unit, e.business_unit),
            "site": e.site,
            "position": e.position,
        }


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
