"""Источник оргструктуры: сотрудники, подразделения, руководители, роли.

Источник не подтверждён (ОВ-3, ОВ-7, Д-1). Пока - импорт из CSV (CsvOrgSource),
место для AD / HR-системы - AdOrgSource.
"""

from __future__ import annotations

import asyncio
import csv
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Protocol

from portal.config import get_settings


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


_RELATIVE = re.compile(r"^-(\d+)d$")


def parse_date(value: str, today: date | None = None) -> date | None:
    """Дата в формате ГГГГ-ММ-ДД или относительно сегодняшнего дня: -45d (для демо-персон)."""
    value = (value or "").strip()
    if not value:
        return None
    match = _RELATIVE.match(value)
    if match:
        return (today or date.today()) - timedelta(days=int(match.group(1)))
    return date.fromisoformat(value)


def _bool(value: str) -> bool:
    return (value or "").strip().lower() in ("1", "true", "да", "yes")


class CsvOrgSource:
    """departments.csv и employees.csv в UTF-8, разделитель - запятая."""

    def __init__(self, directory: Path):
        self.directory = Path(directory)

    async def fetch(self) -> OrgSnapshot:
        return await asyncio.to_thread(self.read)

    def read(self) -> OrgSnapshot:
        departments: list[OrgDepartment] = []
        with open(self.directory / "departments.csv", encoding="utf-8-sig", newline="") as fh:
            for row in csv.DictReader(fh):
                departments.append(
                    OrgDepartment(
                        code=row["code"].strip(),
                        name=row["name"].strip(),
                        parent_code=row.get("parent_code", "").strip() or None,
                        business_unit=row["business_unit"].strip(),
                        is_finance_function=_bool(row.get("is_finance_function", "")),
                    )
                )
        employees: list[OrgEmployee] = []
        with open(self.directory / "employees.csv", encoding="utf-8-sig", newline="") as fh:
            for row in csv.DictReader(fh):
                employees.append(
                    OrgEmployee(
                        ad_login=row["ad_login"].strip(),
                        fio=row["fio"].strip(),
                        email=row.get("email", "").strip() or None,
                        phone=row.get("phone", "").strip() or None,
                        position=row.get("position", "").strip() or None,
                        department_code=row.get("department_code", "").strip() or None,
                        manager_login=row.get("manager_login", "").strip() or None,
                        business_unit=row["business_unit"].strip(),
                        site=row.get("site", "").strip() or None,
                        hire_date=parse_date(row.get("hire_date", "")),
                        roles=[r.strip() for r in row.get("roles", "").split(";") if r.strip()],
                    )
                )
        return OrgSnapshot(departments=departments, employees=employees)


class AdOrgSource:
    """AD / HR-система. Подключается после ответа по источнику оргструктуры (ОВ-3, ОВ-7)."""

    async def fetch(self) -> OrgSnapshot:
        raise NotImplementedError("Источник оргструктуры не подключён: ORG_SOURCE=csv")


def get_org_source() -> OrgSource:
    settings = get_settings()
    if settings.org_source == "ad":
        return AdOrgSource()
    return CsvOrgSource(settings.org_csv_dir)
