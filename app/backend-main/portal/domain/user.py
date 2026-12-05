from dataclasses import dataclass, field
from datetime import date

from portal.models import Department, Employee
from portal.seed.catalog_structure import BUSINESS_UNITS

# Значения, которые можно подставить в форму из профиля (profile_key), - ключи profile_values()
PROFILE_KEYS = frozenset(
    {"fio", "phone", "email", "department", "business_unit", "business_unit_name", "site", "position"}
)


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
