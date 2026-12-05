"""Демо-данные признания и кофе-встреч: благодарности прошлого и текущего квартала, гранулы, мерч, лидеры, пары."""

from datetime import timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from portal.clock import utcnow
from portal.models import (
    CoffeeMessage,
    CoffeePair,
    CoffeeProfile,
    Employee,
    GrainLedger,
    LeaderNomination,
    LeaderStatus,
    MerchItem,
    MerchOrder,
    Thanks,
)
from portal.services.recognition import compute_flags, previous_quarter, quarter_label, quarter_of

MERCH = [
    {
        "code": "badge",
        "name": "Значок «Урожай вклада»",
        "price": 30,
        "sizes": [],
        "stock": 200,
        "description": "Металлический значок с гранулой",
    },
    {
        "code": "notebook",
        "name": "Блокнот в клетку",
        "price": 60,
        "sizes": [],
        "stock": 120,
        "description": "А5, 96 листов, обложка в цветах бренда",
    },
    {
        "code": "mug",
        "name": "Термокружка",
        "price": 120,
        "sizes": [],
        "stock": 60,
        "description": "350 мл, держит тепло 4 часа",
    },
    {
        "code": "tshirt",
        "name": "Футболка",
        "price": 150,
        "sizes": ["S", "M", "L", "XL"],
        "stock": 80,
        "description": "Хлопок, логотип на груди",
    },
    {
        "code": "hoodie",
        "name": "Худи",
        "price": 300,
        "sizes": ["S", "M", "L", "XL", "XXL"],
        "stock": 40,
        "description": "Тёплое худи с капюшоном",
    },
    {
        "code": "backpack",
        "name": "Рюкзак",
        "price": 400,
        "sizes": [],
        "stock": 20,
        "description": "Городской рюкзак с отделением для ноутбука",
    },
]

TEXTS = {
    "kuz_iva": "Пётр за вечер восстановил доступ к общей папке отдела продаж перед сдачей квартального отчёта "
    "клиенту. Без этого мы бы сорвали срок, а так отчёт ушёл вовремя и клиент продлил договор.",
    "pet_ego": "Наталья помогла сверить пакеты МСФО по трём дочерним компаниям и нашла расхождение в "
    "межфирменных расчётах. Благодаря этому закрытие месяца прошло на два дня раньше плана.",
    "sid_pet": "Марина подготовила для коммерческой дирекции понятную выгрузку по маржинальности клиентов "
    "из 1С. По ней мы пересмотрели условия по пяти ключевым контрактам и подняли маржу.",
    "ego_kuz": "Дмитрий объяснил нашей группе, как устроены договоры с крупными клиентами, и помог собрать "
    "шаблон акта сверки. Теперь акты по его клиентам проходят у нас без возвратов.",
    "leb_iva": "Пётр настроил в переговорной видеосвязь с московским офисом за полчаса до важной встречи "
    "с партнёром и остался до конца, чтобы всё работало. Встреча прошла без сбоев.",
    "gro_bel": "Кирилл в выходной день организовал срочную доставку реагентов на площадку, когда сломалась "
    "основная машина. Смена не остановилась, план по выпуску выполнен полностью.",
    "leb_pet": "Марина в сжатые сроки посчитала для нас эффект от новой скидочной программы по МСФО и "
    "показала, где мы теряем деньги. Мы переделали программу до запуска и сэкономили бюджет.",
    "fed_kuz": "Дмитрий договорился с поставщиком упаковки о переносе отгрузки, когда у нас встала линия. "
    "Поставщик подстроился, и мы не заплатили штраф за простой транспорта на площадке.",
    "blv_iva": "Пётр помог инженерному центру новой бизнес-единицы перенести рабочие места в новый корпус "
    "за выходные. В понедельник все двенадцать инженеров начали работу без задержек.",
    "gro_leb": "Ксения помогла с поставкой. Спасибо большое, очень выручила нас в сложной ситуации, "
    "всегда отзывчивая и готовая прийти на помощь коллегам из других подразделений.",
    "kuz_ego": "Наталья за один день провела через ОЦО срочные счета нашего ключевого клиента, хотя они "
    "пришли после закрытия приёма. Клиент получил оплату вовремя и не выставил пени.",
    "ego_kuz2": "Дмитрий собрал от клиента все недостающие документы по корректировкам и сам привёз их в "
    "бухгалтерию, чтобы мы успели закрыть период. Это сэкономило нам неделю переписки.",
    "pav_sid": "Алексей Петрович выступил у нас на планёрке и рассказал про планы продаж. Было интересно, "
    "теперь мы лучше понимаем, откуда берутся объёмы документов в конце каждого месяца.",
}


async def _ensure_merch(session: AsyncSession) -> dict[str, MerchItem]:
    items = {i.code: i for i in (await session.scalars(select(MerchItem))).all()}
    for spec in MERCH:
        row = items.get(spec["code"])
        if row is None:
            row = MerchItem(code=spec["code"], name=spec["name"], price=spec["price"])
            session.add(row)
            items[spec["code"]] = row
        row.name = spec["name"]
        row.description = spec["description"]
        row.price = spec["price"]
        row.sizes = spec["sizes"]
        row.stock = spec["stock"]
        row.is_active = True
    await session.flush()
    return items


async def seed_recognition_demo(session: AsyncSession) -> dict:
    """Повторный запуск заменяет демо-данные признания и кофе."""
    for model in (
        CoffeeMessage,
        CoffeePair,
        CoffeeProfile,
        LeaderStatus,
        LeaderNomination,
        MerchOrder,
        GrainLedger,
        Thanks,
    ):
        await session.execute(delete(model))
    items = await _ensure_merch(session)
    people = {e.ad_login: e for e in (await session.scalars(select(Employee))).all()}

    def eid(login: str) -> int:
        return people[login].id

    now = utcnow()
    cq = quarter_of(now)
    pq = previous_quarter(cq)
    quarter_start = now.replace(
        month=3 * ((now.month - 1) // 3) + 1, day=1, hour=9, minute=0, second=0, microsecond=0
    )
    pq_time = quarter_start - timedelta(days=30)

    def thanks(sender, recipient, reason, key, quarter, status, created, **extra) -> Thanks:
        values = {
            "flags": [],
            "contribution_missing": False,
            "clarification_requested": False,
            "excluded_from_leaders": False,
            **extra,
        }
        row = Thanks(
            sender_id=eid(sender),
            recipient_id=eid(recipient),
            reason=reason,
            text=TEXTS[key],
            source="profile",
            quarter=quarter,
            status=status,
            created_at=created,
            **values,
        )
        session.add(row)
        return row

    hr = eid("orlova.e")
    released = [
        thanks("kuznetsov.d", "ivanov.p", "beyond_duty", "kuz_iva", pq, "released", pq_time),
        thanks("petrova.m", "egorova.n", "cross_project", "pet_ego", pq, "released", pq_time),
        thanks("sidorov.a", "petrova.m", "cross_project", "sid_pet", pq, "released", pq_time),
        thanks("egorova.n", "kuznetsov.d", "values", "ego_kuz", pq, "released", pq_time),
        thanks("lebedeva.k", "ivanov.p", "improvement", "leb_iva", pq, "released", pq_time),
        thanks("gromova.t", "belov.k", "beyond_duty", "gro_bel", pq, "released", pq_time),
    ]
    for row in released:
        row.decided_by, row.decided_at, row.released_at = (
            hr,
            pq_time + timedelta(days=2),
            now - timedelta(days=60),
        )
    approved = [
        thanks("lebedeva.k", "petrova.m", "over_result", "leb_pet", cq, "approved", now - timedelta(days=20)),
        thanks(
            "fedorov.v", "kuznetsov.d", "cross_project", "fed_kuz", cq, "approved", now - timedelta(days=15)
        ),
        thanks("belova.o", "ivanov.p", "improvement", "blv_iva", cq, "approved", now - timedelta(days=12)),
        thanks(
            "gromova.t",
            "lebedeva.k",
            "values",
            "gro_leb",
            cq,
            "approved",
            now - timedelta(days=10),
            contribution_missing=True,
        ),
    ]
    for row in approved:
        row.decided_by, row.decided_at = hr, row.created_at + timedelta(days=1)
    thanks(
        "pavlov.r",
        "sidorov.a",
        "other",
        "pav_sid",
        cq,
        "returned",
        now - timedelta(days=6),
        hr_comment="Опишите, что именно сделал коллега для вашей работы и какой результат получился",
        decided_by=hr,
        decided_at=now - timedelta(days=5),
    )
    pending = [
        thanks("kuznetsov.d", "egorova.n", "beyond_duty", "kuz_ego", cq, "pending", now - timedelta(days=3)),
        thanks("egorova.n", "kuznetsov.d", "beyond_duty", "ego_kuz2", cq, "pending", now - timedelta(days=2)),
        thanks("volkov.s", "lebedeva.k", "over_result", "leb_pet", cq, "pending", now - timedelta(days=1)),
    ]
    await session.flush()
    for row in pending:
        row.flags = await compute_flags(session, row)

    for row in released:
        session.add(
            GrainLedger(
                employee_id=row.recipient_id,
                amount=10,
                kind="thanks",
                reason=f"Благодарность за {quarter_label(pq)}",
                ref_id=row.id,
                created_at=row.released_at,
            )
        )
    session.add(
        GrainLedger(
            employee_id=eid("petrova.m"),
            amount=50,
            kind="manual",
            reason="Наставничество",
            comment="Ввела в работу двух новых специалистов",
            author_id=hr,
            created_at=now - timedelta(days=40),
        )
    )
    session.add(
        GrainLedger(
            employee_id=eid("egorova.n"),
            amount=40,
            kind="manual",
            reason="Рационализаторское предложение",
            comment="Новый шаблон акта сверки",
            author_id=hr,
            created_at=now - timedelta(days=35),
        )
    )
    order = MerchOrder(
        employee_id=eid("egorova.n"),
        item_id=items["badge"].id,
        size=None,
        site="Березники",
        price=items["badge"].price,
        status="ready",
        created_at=now - timedelta(days=30),
        updated_at=now - timedelta(days=28),
    )
    session.add(order)
    await session.flush()
    session.add(
        GrainLedger(
            employee_id=eid("egorova.n"),
            amount=-order.price,
            kind="merch",
            reason=f"Заказ M-{order.id:06d}: {items['badge'].name}",
            ref_id=order.id,
            created_at=order.created_at,
        )
    )
    items["badge"].stock -= 1

    session.add(
        LeaderNomination(
            quarter=pq,
            manager_id=eid("sokolov.i"),
            employee_id=eid("ivanov.p"),
            justification="Больше всех благодарностей от других подразделений, "
            "закрыл переезд рабочих мест без простоя",
            status="approved",
            approver_id=eid("kovalev.n"),
            decided_at=now - timedelta(days=55),
            created_at=now - timedelta(days=58),
        )
    )
    session.add(
        LeaderStatus(
            employee_id=eid("ivanov.p"),
            kind="quarter",
            period=pq,
            approved_by=eid("kovalev.n"),
            created_at=now - timedelta(days=55),
        )
    )

    coffee = {
        "kuznetsov.d": ("online", "monthly", ["бег", "настольные игры"]),
        "egorova.n": ("online", "biweekly", ["книги", "йога"]),
        "belova.o": ("online", "monthly", ["велосипед"]),
        "ivanov.p": ("online", "monthly", ["фотография", "электроника"]),
        "lebedeva.k": ("online", "monthly", ["путешествия"]),
        "belov.k": ("online", "monthly", ["рыбалка"]),
        "petrova.m": ("onsite", "monthly", ["театр"]),
        "gromova.t": ("onsite", "monthly", ["садоводство"]),
    }
    for login, (fmt, freq, interests) in coffee.items():
        session.add(
            CoffeeProfile(
                employee_id=eid(login),
                enabled=True,
                frequency=freq,
                format=fmt,
                interests=interests,
                visibility="all",
                channel="portal",
                priority=False,
            )
        )

    def pair(a, b, days_ago, status, **extra) -> CoffeePair:
        created = now - timedelta(days=days_ago)
        row = CoffeePair(
            period=created.date().isoformat(),
            employee_a=eid(a),
            employee_b=eid(b),
            status=status,
            format="online",
            created_at=created,
            updated_at=created + timedelta(days=3),
            **extra,
        )
        session.add(row)
        return row

    pair(
        "kuznetsov.d",
        "belova.o",
        60,
        "done",
        met_a=True,
        met_b=True,
        meeting_at=now - timedelta(days=57),
        proposed_by=eid("kuznetsov.d"),
    )
    pair(
        "kuznetsov.d",
        "ivanov.p",
        32,
        "done",
        met_a=True,
        met_b=True,
        meeting_at=now - timedelta(days=29),
        proposed_by=eid("ivanov.p"),
    )
    current = pair(
        "kuznetsov.d",
        "egorova.n",
        5,
        "scheduled",
        meeting_at=now - timedelta(days=1),
        proposed_by=eid("egorova.n"),
    )
    await session.flush()
    session.add(
        CoffeeMessage(
            pair_id=current.id,
            sender_id=eid("egorova.n"),
            text="Добрый день! Предлагаю созвониться в четверг в 12:00, удобно?",
            created_at=now - timedelta(days=4),
        )
    )
    session.add(
        CoffeeMessage(
            pair_id=current.id,
            sender_id=eid("kuznetsov.d"),
            text="Отлично, договорились!",
            created_at=now - timedelta(days=4, hours=-1),
        )
    )
    await session.commit()
    return {
        "thanks": len(released) + len(approved) + 1 + len(pending),
        "merch_items": len(items),
        "coffee_profiles": len(coffee),
        "coffee_pairs": 3,
    }
