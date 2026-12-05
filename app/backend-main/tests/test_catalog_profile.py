"""Настройки сотрудника при первом входе и после синхронизации оргструктуры. Нужна PostgreSQL."""

import asyncio
from datetime import date

import pytest
from sqlalchemy import delete, select

pytestmark = pytest.mark.usefixtures("database")


async def test_first_visit_parallel_requests(client, as_user):
    """Фронтенд при первом входе запрашивает /me и /home одновременно: строки настроек ещё нет."""
    from portal.db import session_factory
    from portal.models import Employee, UserSettings

    headers = await as_user("morozov.i")
    async with session_factory()() as session:
        employee_id = await session.scalar(select(Employee.id).where(Employee.ad_login == "morozov.i"))
        await session.execute(delete(UserSettings).where(UserSettings.employee_id == employee_id))
        await session.commit()

    responses = await asyncio.gather(
        client.get("/api/me", headers=headers),
        client.get("/api/home", headers=headers),
        client.get("/api/me", headers=headers),
    )
    assert [r.status_code for r in responses] == [200, 200, 200], [r.text for r in responses]
    assert responses[0].json()["settings"]["onboarding_done"] is False
    restored = await client.patch("/api/me/settings", json={"onboarding_done": True}, headers=headers)
    assert restored.status_code == 200


async def test_sync_org_creates_settings(client):
    from portal.db import session_factory
    from portal.domain.orgsource import OrgEmployee, OrgSnapshot
    from portal.models import Employee, UserSettings
    from portal.services.org import sync_org

    newcomer = OrgEmployee(
        ad_login="test.newcomer",
        fio="Новиков Тест Тестович",
        email=None,
        phone=None,
        position=None,
        department_code=None,
        manager_login=None,
        business_unit="UH",
        site="Пермь",
        hire_date=date.today(),
    )

    class Source:
        async def fetch(self) -> OrgSnapshot:
            return OrgSnapshot(departments=[], employees=[newcomer])

    async with session_factory()() as session:
        try:
            await sync_org(session, Source(), deactivate_missing=False)
            employee_id = await session.scalar(
                select(Employee.id).where(Employee.ad_login == newcomer.ad_login)
            )
            settings = await session.get(UserSettings, employee_id)
            assert settings is not None and settings.onboarding_done is False
        finally:
            await session.execute(delete(Employee).where(Employee.ad_login == newcomer.ad_login))
            await session.commit()
