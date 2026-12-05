"""Импорт каталога из выгрузки 2025, дерево Помощника, новости и демо-активность тестовых персон."""

import asyncio
import logging
import random
import uuid
from datetime import timedelta
from pathlib import Path
from typing import Any

from openpyxl import load_workbook
from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from portal.clock import utcnow
from portal.config import get_settings
from portal.models import (
    BotNode,
    Category,
    Employee,
    Favorite,
    ItiliumStubTicket,
    News,
    Service,
    ServiceLegacyMap,
    ServiceStats,
    Synonym,
    Ticket,
    TicketStatusHistory,
    UserSettings,
)
from portal.search import holder
from portal.seed.bot_tree import BOT_TREE
from portal.seed.catalog_structure import CATEGORIES, CLARIFICATIONS, PROFILE_FIELDS, SERVICES
from portal.services.catalog import external_links
from portal.services.profile import DEFAULT_PREFS

log = logging.getLogger(__name__)

SHEET = "TDSheet"
NAME_COLUMN = 0
COUNT_COLUMN = 4


def read_catalog_counts(path: Path) -> dict[str, int]:
    """Темы обращений и число зарегистрированных обращений за 2025 год (источник «Портал»)."""
    workbook = load_workbook(path, read_only=True, data_only=True)
    sheet = workbook[SHEET]
    counts: dict[str, int] = {}
    for row in sheet.iter_rows(values_only=True):
        if not row or row[NAME_COLUMN] is None:
            continue
        name = str(row[NAME_COLUMN]).strip()
        count = row[COUNT_COLUMN] if len(row) > COUNT_COLUMN else None
        if not name or name == "Итого" or not isinstance(count, int | float):
            continue
        # Дубли тем в выгрузке («ЗНИ», «Неисправность оборудования») суммируются
        counts[name] = counts.get(name, 0) + int(count)
    workbook.close()
    return counts


async def import_catalog(session: AsyncSession, xlsx: Path) -> dict[str, Any]:
    counts = read_catalog_counts(xlsx)
    links = external_links()

    categories: dict[str, Category] = {c.code: c for c in (await session.scalars(select(Category))).all()}
    for order, item in enumerate(CATEGORIES):
        row = categories.get(item["code"])
        if row is None:
            row = Category(code=item["code"], name=item["name"])
            session.add(row)
            categories[item["code"]] = row
        row.name = item["name"]
        row.description = item.get("description")
        row.icon = item.get("icon")
        row.sort_order = order
    await session.flush()

    services: dict[str, Service] = {s.code: s for s in (await session.scalars(select(Service))).all()}
    used_legacy: set[str] = set()
    totals: dict[str, int] = {}
    for item in SERVICES:
        row = services.get(item["code"])
        if row is None:
            row = Service(
                code=item["code"],
                category_id=categories[item["category"]].id,
                name=item["name"],
                type=item["type"],
            )
            session.add(row)
            services[item["code"]] = row
        external = item.get("external_url")
        row.category_id = categories[item["category"]].id
        row.name = item["name"]
        row.description = item.get("description")
        row.type = item["type"]
        row.sla_days = item["sla_days"]
        row.synonyms = item.get("synonyms", [])
        row.keywords = item.get("keywords", [])
        row.examples = item.get("examples", [])
        fields = item.get("form", {}).get("fields", [])
        row.form_schema = {"fields": ([] if external else PROFILE_FIELDS) + fields}
        row.is_finance = item.get("is_finance", False)
        row.business_units = item.get("business_units")
        row.external_url = links.get(external, external) if external else None
        row.itilium_service_code = item.get("itilium_service_code")
        row.is_active = True
    await session.flush()

    await session.execute(delete(ServiceLegacyMap))
    missing: list[str] = []
    for item in SERVICES:
        service = services[item["code"]]
        total = 0
        for name in item.get("legacy", []):
            count = counts.get(name)
            if count is None:
                missing.append(name)
                count = 0
            used_legacy.add(name)
            total += count
            session.add(
                ServiceLegacyMap(
                    source="catalog_2025", old_service_code=name, service_id=service.id, requests_year=count
                )
            )
        for name in item.get("new_bu_legacy", []):
            session.add(
                ServiceLegacyMap(
                    source="new_bu", old_service_code=name, service_id=service.id, requests_year=0
                )
            )
        totals[item["code"]] = total

    stats = {
        s.service_id: s
        for s in (
            await session.scalars(select(ServiceStats).where(ServiceStats.department_id.is_(None)))
        ).all()
    }
    for code, total in totals.items():
        service = services[code]
        row = stats.get(service.id)
        if row is None:
            row = ServiceStats(
                service_id=service.id,
                department_id=None,
                imported_requests=0,
                requests_year=0,
                popularity=0.0,
            )
            session.add(row)
        row.imported_requests = total
        row.requests_year = max(row.requests_year, total)

    # Стартовые уточнения пересоздаются, заведённые 1-й линией через /admin/synonyms остаются
    await session.execute(
        delete(Synonym).where(
            Synonym.needs_clarification.is_(True),
            Synonym.service_id.is_(None),
            Synonym.term.in_([item["term"] for item in CLARIFICATIONS]),
        )
    )
    for item in CLARIFICATIONS:
        session.add(
            Synonym(
                term=item["term"],
                service_id=None,
                needs_clarification=True,
                clarification_options=[
                    {"label": o["label"], "service_id": services[o["service_code"]].id, "query": o["query"]}
                    for o in item["options"]
                ],
            )
        )
    await session.commit()
    holder.invalidate()

    unmapped = sorted(set(counts) - used_legacy)
    if unmapped:
        log.warning("catalog themes without a new service: %s", unmapped)
    if missing:
        log.warning("legacy themes not found in the export: %s", missing)
    return {
        "categories": len(CATEGORIES),
        "services": len(SERVICES),
        "themes_in_export": len(counts),
        "themes_mapped": len(used_legacy & set(counts)),
        "themes_unmapped": unmapped,
        "legacy_missing": missing,
        "requests_mapped": sum(totals.values()),
        "requests_total": sum(counts.values()),
    }


async def import_bot_tree(session: AsyncSession) -> int:
    existing = {n.code: n for n in (await session.scalars(select(BotNode))).all()}
    seen: set[str] = set()

    def upsert(item: dict[str, Any], order: int) -> BotNode:
        row = existing.get(item["code"])
        if row is None:
            row = BotNode(code=item["code"], title=item["title"])
            session.add(row)
            existing[item["code"]] = row
        row.title = item["title"]
        row.answer = item.get("answer")
        row.actions = item.get("actions", [])
        row.keywords = item.get("keywords", [])
        row.is_quick = bool(item.get("quick", False))
        row.sort_order = order
        seen.add(item["code"])
        return row

    for order, item in enumerate(BOT_TREE):
        node = upsert(item, order)
        node.parent_id = None
        await session.flush()
        for child_order, child in enumerate(item.get("children", [])):
            child_row = upsert(child, child_order)
            child_row.parent_id = node.id
    await session.flush()
    for code, row in existing.items():
        if code not in seen:
            await session.delete(row)
    await session.commit()
    return len(seen)


NEWS = [
    {
        "title": "Сервисный портал 2.0: пишите своими словами",
        "body": "Строка поиска понимает бытовые формулировки, сокращения и опечатки. Если услуга не нашлась - "
        "подайте заявку своими словами.",
        "site": None,
        "days_ago": 1,
    },
    {
        "title": "Помощник оформляет справки за 3 действия",
        "body": "Напишите «справка 2ндфл» - Помощник подставит данные из профиля и предложит отправить заявку.",
        "site": None,
        "days_ago": 3,
    },
    {
        "title": "Пермь: плановые работы в сети 14 декабря",
        "body": "С 22:00 до 02:00 возможны перерывы в работе удалённого рабочего стола.",
        "site": "Пермь",
        "days_ago": 2,
    },
    {
        "title": "Березники: новый пункт выдачи справок ОРК",
        "body": "Справки теперь можно получить в административном корпусе, кабинет 105.",
        "site": "Березники",
        "days_ago": 4,
    },
    {
        "title": "Москва: замена принтеров на 5 этаже",
        "body": "Новые МФУ подключаются автоматически, заявка на подключение не нужна.",
        "site": "Москва",
        "days_ago": 5,
    },
]


async def import_news(session: AsyncSession) -> int:
    await session.execute(delete(News))
    now = utcnow()
    for item in NEWS:
        session.add(
            News(
                title=item["title"],
                body=item["body"],
                site=item["site"],
                published_at=now - timedelta(days=item["days_ago"]),
            )
        )
    await session.commit()
    return len(NEWS)


# История заявок тестовых персон: (логин, код услуги, дней назад, статус, поля)
DEMO_TICKETS: list[tuple[str, str, int, str, dict[str, Any]]] = [
    ("petrova.m", "fin_robots_uuo", 5, "done", {"robot": "УУО-1", "period": "Ноябрь 2026"}),
    ("petrova.m", "fin_robots_uuo", 35, "done", {"robot": "УУО-1", "period": "Октябрь 2026"}),
    ("petrova.m", "fin_robots_uuo", 66, "done", {"robot": "УУО-1", "period": "Сентябрь 2026"}),
    ("petrova.m", "fin_month_close", 4, "done", {"period": "Ноябрь 2026"}),
    ("petrova.m", "fin_month_close", 34, "done", {"period": "Октябрь 2026"}),
    ("petrova.m", "fin_edo_in", 12, "done", {"counterparty": "ООО «Поставщик», ИНН 5900000000"}),
    ("petrova.m", "fin_edo_in", 48, "done", {"counterparty": "АО «Транспорт», ИНН 5900000001"}),
    (
        "petrova.m",
        "access_is",
        2,
        "data_request",
        {
            "system": "1С:Консолидация",
            "role": "Пользователь",
            "period": "Постоянно",
            "reason": "Сверка пакетов МСФО",
        },
    ),
    ("kuznetsov.d", "tech_cartridge", 20, "done", {"printer": "Кабинет 312"}),
    ("kuznetsov.d", "tech_cartridge", 61, "done", {"printer": "Кабинет 312"}),
    (
        "kuznetsov.d",
        "acc_contractor_extend",
        30,
        "done",
        {"contractor_fio": "Смирнов Олег Иванович", "company": "ООО «Подрядчик»", "until": "2026-12-31"},
    ),
    (
        "kuznetsov.d",
        "acc_contractor_extend",
        120,
        "done",
        {"contractor_fio": "Смирнов Олег Иванович", "company": "ООО «Подрядчик»", "until": "2026-11-30"},
    ),
    ("kuznetsov.d", "hr_ndfl", 70, "done", {"year": 2025, "copies": 1, "delivery": "В ОРК своей площадки"}),
    (
        "kuznetsov.d",
        "broken_printer",
        1,
        "in_progress",
        {"printer": "Кабинет 312", "what": "Зажёвывает бумагу"},
    ),
    (
        "sidorov.a",
        "access_folder",
        15,
        "done",
        {"path": "\\\\fs01\\sales", "level": "Чтение и запись", "period": "Постоянно"},
    ),
    ("belova.o", "tech_install", 10, "done", {"program": "Lotus Notes"}),
    (
        "egorova.n",
        "fin_invoice",
        3,
        "review",
        {"counterparty": "ООО «Поставщик»", "doc_number": "№ 15 от 01.12.2026"},
    ),
    ("volkov.s", "fin_robots_uuo", 6, "done", {"robot": "УУО-2", "period": "Ноябрь 2026"}),
    ("pavlov.r", "fin_reconciliation", 8, "done", {"counterparty": "АО «Транспорт»", "period": "2026"}),
]

DEMO_FAVORITES = {
    "petrova.m": ["fin_robots_uuo", "fin_month_close", "fin_edo_in"],
    "kuznetsov.d": ["acc_contractor_extend"],
}


async def seed_demo_activity(session: AsyncSession) -> int:
    """Заявки, «Избранное» и настройки тестовых персон. Повторный запуск заменяет демо-заявки."""
    rnd = random.Random(42)
    employees = {e.ad_login: e for e in (await session.scalars(select(Employee))).all()}
    services = {s.code: s for s in (await session.scalars(select(Service))).all()}

    demo_logins = {login for login, *_ in DEMO_TICKETS}
    demo_ids = [employees[login].id for login in demo_logins if login in employees]
    await session.execute(delete(Ticket).where(Ticket.employee_id.in_(demo_ids), Ticket.source == "demo"))
    await session.execute(delete(ItiliumStubTicket).where(ItiliumStubTicket.payload["demo"].astext == "true"))

    now = utcnow()
    created = 0
    for login, code, days_ago, status, fields in DEMO_TICKETS:
        employee = employees.get(login)
        service = services.get(code)
        if employee is None or service is None:
            continue
        created_at = now - timedelta(days=days_ago, hours=rnd.randint(1, 8))
        profile = {
            "fio": employee.fio,
            "phone": employee.phone,
            "business_unit": employee.business_unit,
            "department": employee.department.name if employee.department else None,
        }
        stub = ItiliumStubTicket(
            number=f"tmp-{uuid.uuid4().hex[:20]}",
            payload={"demo": "true", "service_code": code, "employee_login": login, "fields": fields},
            status=status,
            executor_login="ivanov.p",
            executor_name="Иванов Пётр Алексеевич",
            category_code=service.category.code if service.category else None,
            comments=[],
            auto_progress=False,
            due_at=created_at + timedelta(days=service.sla_days),
            created_at=created_at,
            updated_at=created_at + timedelta(hours=2),
        )
        session.add(stub)
        await session.flush()
        stub.number = f"{1_900_000 + stub.id:010d}"
        ticket = Ticket(
            itilium_id=str(stub.id),
            number=stub.number,
            employee_id=employee.id,
            service_id=service.id,
            category_id=service.category_id,
            status=status,
            fields={**profile, **fields},
            urgency="normal",
            is_free_form=False,
            source="demo",
            executor_id=employees["ivanov.p"].id if "ivanov.p" in employees else None,
            executor_name="Иванов Пётр Алексеевич",
            due_at=stub.due_at,
            created_at=created_at,
            updated_at=stub.updated_at,
            closed_at=stub.updated_at if status == "done" else None,
            rating=5 if status == "done" else None,
        )
        session.add(ticket)
        await session.flush()
        session.add(
            TicketStatusHistory(
                ticket_id=ticket.id, status="queued", comment="Заявка зарегистрирована", created_at=created_at
            )
        )
        if status != "queued":
            comment = "Уточните, пожалуйста, роль и обоснование доступа" if status == "data_request" else None
            session.add(
                TicketStatusHistory(
                    ticket_id=ticket.id,
                    status=status,
                    comment=comment,
                    author="Иванов Пётр Алексеевич",
                    created_at=stub.updated_at,
                )
            )
        created += 1

    for login, codes in DEMO_FAVORITES.items():
        employee = employees.get(login)
        if employee is None:
            continue
        await session.execute(delete(Favorite).where(Favorite.employee_id == employee.id))
        for position, code in enumerate(codes):
            if code in services:
                session.add(
                    Favorite(employee_id=employee.id, service_id=services[code].id, position=position)
                )

    # Онбординг уже пройден у всех, кроме новичка
    for login, employee in employees.items():
        row = await session.get(UserSettings, employee.id)
        if row is None:
            row = UserSettings(
                employee_id=employee.id,
                hide_from_feed=False,
                hidden_cards=[],
                notification_prefs=dict(DEFAULT_PREFS),
                onboarding_done=True,
            )
            session.add(row)
        row.onboarding_done = login != "novikova.a"
    await session.commit()
    return created


async def is_empty(session: AsyncSession) -> bool:
    return (await session.scalar(select(func.count()).select_from(Service))) == 0


async def reset_demo(session: AsyncSession) -> None:
    """Очистка данных перед повторной загрузкой демо (структура БД не трогается)."""
    await session.execute(
        text(
            "TRUNCATE ticket_status_history, attachment, ticket, search_log, bot_event, notification, "
            "push_subscription, favorite, itilium_stub_ticket, audit_log, thanks, grain_ledger, merch_order, "
            "leader_nomination, leader_status, coffee_message, coffee_complaint, coffee_pair, coffee_profile "
            "RESTART IDENTITY CASCADE"
        )
    )
    await session.commit()
    # Строк attachment больше нет - файлы вложений тоже не нужны
    await asyncio.to_thread(_clear_uploads, get_settings().upload_dir)


def _clear_uploads(path: Path) -> None:
    # Только то, что пишет загрузка вложений: <employee_id>/<uuid>, даже если UPLOAD_DIR указали неудачно
    for file in path.glob("*/*"):
        if file.parent.name.isdigit() and len(file.name) == 32 and file.is_file():
            file.unlink(missing_ok=True)
