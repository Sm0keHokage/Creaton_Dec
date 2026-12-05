"""«Частые» на тестовых персонах: окно 6 месяцев, финансовые услуги, добор популярным. Нужна PostgreSQL."""

from datetime import timedelta

import pytest
from sqlalchemy import delete, select

pytestmark = pytest.mark.usefixtures("database")


async def test_history_window_and_finance(client, as_user):
    """Заявки старше 6 месяцев не считаются; финансовые услуги вне финансовой функции не показываются."""
    from portal.clock import utcnow
    from portal.db import session_factory
    from portal.models import Employee, Service, Ticket
    from portal.services.stats import history_counts

    codes = ["fin_robots_uuo", "hr_ndfl", "tech_cartridge"]
    plan = [
        ("fin_robots_uuo", 3),
        ("fin_robots_uuo", 20),
        ("hr_ndfl", 5),
        ("hr_ndfl", 40),
        ("tech_cartridge", 200),
        ("tech_cartridge", 210),
    ]
    async with session_factory()() as session:
        employee_id = await session.scalar(select(Employee.id).where(Employee.ad_login == "fedorov.v"))
        rows = await session.execute(select(Service.code, Service.id).where(Service.code.in_(codes)))
        services = dict(rows.all())
        now = utcnow()
        tickets = [
            Ticket(
                employee_id=employee_id,
                service_id=services[code],
                status="done",
                created_at=now - timedelta(days=days),
            )
            for code, days in plan
        ]
        session.add_all(tickets)
        await session.commit()
        ids = [t.id for t in tickets]
        try:
            counts = await history_counts(session, employee_id)
            assert counts[services["hr_ndfl"]] == 2 and services["tech_cartridge"] not in counts
            assert (await history_counts(session, employee_id, months=12))[services["tech_cartridge"]] == 2

            frequent = (await client.get("/api/frequent", headers=await as_user("fedorov.v"))).json()
            assert frequent["basis"] == "history"
            assert [i["service"]["code"] for i in frequent["items"]] == ["hr_ndfl"]
            assert frequent["items"][0]["count"] == 2
            assert frequent["items"][0]["last_ticket_id"] == ids[2]
        finally:
            await session.execute(delete(Ticket).where(Ticket.id.in_(ids)))
            await session.commit()


async def test_department_filled_with_company(client, as_user):
    """В ОЦО у Павлова две популярные услуги: «Частые» добираются популярным в компании,
    у финансовой функции финансовые услуги идут первыми."""
    frequent = (await client.get("/api/frequent", headers=await as_user("pavlov.r"))).json()
    assert frequent["basis"] == "department"
    assert frequent["caption"] == "Популярное в подразделении и компании"
    codes = [i["service"]["code"] for i in frequent["items"]]
    assert len(set(codes)) == len(codes) == 5
    assert set(codes[:2]) == {"fin_invoice", "fin_reconciliation"}
    flags = [i["service"]["is_finance"] for i in frequent["items"]]
    assert flags == sorted(flags, reverse=True)
