from dataclasses import dataclass, field
from datetime import date
from typing import Protocol


@dataclass
class OrgDepartment:
    code: str
    name: str
    parent_code: str | None
    business_unit: str
    is_finance_function: bool


@dataclass
class OrgEmployee:
    ad_login: str
    fio: str
    email: str | None
    phone: str | None
    position: str | None
    department_code: str | None
    manager_login: str | None
    business_unit: str
    site: str | None
    hire_date: date | None
    roles: list[str] = field(default_factory=list)


@dataclass
class OrgSnapshot:
    departments: list[OrgDepartment]
    employees: list[OrgEmployee]


class OrgSource(Protocol):
    async def fetch(self) -> OrgSnapshot: ...
