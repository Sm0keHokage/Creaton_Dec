"""Синхронизация оргструктуры из OrgSource (CSV сейчас, AD / HR-система на этапе 9)."""

import logging

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from portal.domain.orgsource import OrgSource
from portal.models import ROLES, Department, Employee, RoleAssignment, UserSettings
from portal.services.profile import default_settings

log = logging.getLogger(__name__)

SETTINGS_BATCH = 1000


async def sync_org(
    session: AsyncSession, source: OrgSource, deactivate_missing: bool = True
) -> dict[str, int]:
    snapshot = await source.fetch()

    departments = {d.code: d for d in (await session.scalars(select(Department))).all()}
    for item in snapshot.departments:
        row = departments.get(item.code)
        if row is None:
            row = Department(
                code=item.code,
                name=item.name,
                business_unit=item.business_unit,
                is_finance_function=item.is_finance_function,
            )
            session.add(row)
            departments[item.code] = row
        row.name = item.name
        row.business_unit = item.business_unit
        row.is_finance_function = item.is_finance_function
    await session.flush()
    for item in snapshot.departments:
        parent = departments.get(item.parent_code) if item.parent_code else None
        departments[item.code].parent_id = parent.id if parent else None

    employees = {e.ad_login: e for e in (await session.scalars(select(Employee))).all()}
    seen: set[str] = set()
    created: list[Employee] = []
    for item in snapshot.employees:
        seen.add(item.ad_login)
        row = employees.get(item.ad_login)
        if row is None:
            row = Employee(ad_login=item.ad_login, fio=item.fio, business_unit=item.business_unit)
            session.add(row)
            employees[item.ad_login] = row
            created.append(row)
        department = departments.get(item.department_code) if item.department_code else None
        row.fio = item.fio
        row.email = item.email
        row.phone = item.phone
        row.position = item.position
        row.department_id = department.id if department else None
        row.business_unit = item.business_unit
        row.site = item.site
        row.hire_date = item.hire_date
        row.is_active = True
    await session.flush()
    # Настройки создаются вместе с сотрудником, а не при его первом входе. Пачками: в одном запросе
    # asyncpg принимает не больше 32767 параметров, а первая выгрузка оргструктуры - тысячи сотрудников
    for start in range(0, len(created), SETTINGS_BATCH):
        await session.execute(
            pg_insert(UserSettings)
            .values([default_settings(row.id) for row in created[start : start + SETTINGS_BATCH]])
            .on_conflict_do_nothing(index_elements=["employee_id"])
        )

    for item in snapshot.employees:
        row = employees[item.ad_login]
        manager = employees.get(item.manager_login) if item.manager_login else None
        row.manager_id = manager.id if manager else None
        await session.execute(delete(RoleAssignment).where(RoleAssignment.employee_id == row.id))
        for role in item.roles:
            if role in ROLES:
                session.add(RoleAssignment(employee_id=row.id, role=role))
            else:
                log.warning("unknown role %s for %s", role, item.ad_login)

    deactivated = 0
    if deactivate_missing:
        for login, row in employees.items():
            if login not in seen and row.is_active:
                row.is_active = False
                deactivated += 1
    await session.commit()
    return {
        "departments": len(snapshot.departments),
        "employees": len(snapshot.employees),
        "deactivated": deactivated,
    }
