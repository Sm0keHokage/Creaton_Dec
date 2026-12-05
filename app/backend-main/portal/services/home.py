"""Главная и правила персонализации. Правила проверяются по порядку."""

from datetime import timedelta

from sqlalchemy import extract, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from portal.clock import utcnow
from portal.config import get_settings
from portal.domain.user import CurrentUser
from portal.models import WAITING_STATUSES, News, Service, Thanks, Ticket
from portal.schemas.home import (
    Banner,
    BannerAction,
    FrequentItemOut,
    FrequentOut,
    HomeResponse,
    Modules,
    NewsOut,
    Onboarding,
    OnboardingStep,
    SecondaryCard,
)
from portal.services.catalog import favorite_ids, list_categories
from portal.services.favorites import frequent, list_favorites
from portal.services.profile import get_settings_row
from portal.services.tickets import to_short

SEARCH_HINT = "Например: не печатает принтер"

ONBOARDING_STEPS = [
    OnboardingStep(
        target="search",
        title="Ищите своими словами",
        text="Напишите, что случилось, — поиск поймёт синонимы и опечатки.",
    ),
    OnboardingStep(
        target="favorites",
        title="Соберите своё избранное",
        text="Нажмите на звезду у услуги — она появится здесь. До 8 услуг, порядок меняется перетаскиванием.",
    ),
    OnboardingStep(
        target="assistant",
        title="Не знаете, как назвать услугу? Спросите помощника",
        text="Рута подберёт услугу и оформит заявку из вашего текста.",
    ),
]


def search_hint(user: CurrentUser) -> str:
    """Подсказка в поиске под роль: новичок, финансист или остальные."""
    if user.is_newbie():
        return "Например, нужен доступ к почте"
    if user.is_finance_function:
        return "Например, нужен акт сверки"
    return "Например, не работает 1С"


async def rule_newbie(session: AsyncSession, user: CurrentUser) -> list[Banner]:
    if not user.is_newbie():
        return []
    return [
        Banner(
            key="howto",
            kind="howto",
            title="Как подать заявку за 30 секунд",
            text="Покажем на примере справки 2-НДФЛ: найти услугу, проверить поля, отправить.",
            action=BannerAction(label="Начать знакомство", kind="onboarding"),
        )
    ]


async def rule_waiting(session: AsyncSession, user: CurrentUser) -> list[Banner]:
    tickets = (
        await session.scalars(
            select(Ticket)
            .where(Ticket.employee_id == user.id, Ticket.status.in_(WAITING_STATUSES))
            .order_by(Ticket.updated_at.desc())
            .limit(3)
        )
    ).all()
    return [
        Banner(
            key=f"waiting:{t.id}",
            kind="waiting",
            title=f"Заявка № {t.number} ждёт вашего ответа",
            text=t.service.name if t.service else t.query_text,
            action=BannerAction(label="Ответить", url=f"/tickets/{t.id}"),
            ticket_id=t.id,
        )
        for t in tickets
    ]


def times_word(count: int) -> str:
    """«2 раза», «5 раз», «22 раза»."""
    return "раза" if count % 10 in (2, 3, 4) and count % 100 not in (12, 13, 14) else "раз"


async def rule_repeated_topic(session: AsyncSession, user: CurrentUser) -> list[Banner]:
    """2+ заявки одной темы за 3 месяца - предложение добавить услугу в «Избранное»."""
    since = utcnow() - timedelta(days=92)
    rows = (
        await session.execute(
            select(Ticket.service_id, func.count())
            .where(Ticket.employee_id == user.id, Ticket.service_id.is_not(None), Ticket.created_at >= since)
            .group_by(Ticket.service_id)
            .having(func.count() >= 2)
            .order_by(func.count().desc())
        )
    ).all()
    favorites = await favorite_ids(session, user.id)
    banners = []
    for service_id, count in rows:
        if service_id in favorites:
            continue
        service = await session.get(Service, service_id)
        if service is None or not service.is_active:
            continue
        banners.append(
            Banner(
                key=f"topic:{service_id}",
                kind="topic",
                title=f"Вы уже {count} {times_word(count)} заказывали «{service.name}»",
                text="Добавьте услугу в «Избранное», чтобы подавать заявку с главной в один клик.",
                action=BannerAction(label="Добавить в избранное", kind="add_favorite", service_id=service_id),
                service_id=service_id,
            )
        )
        break
    return banners


RULES = [rule_newbie, rule_waiting, rule_repeated_topic]


async def news_for(session: AsyncSession, user: CurrentUser, limit: int = 5) -> list[NewsOut]:
    """Новости своей площадки и общие."""
    rows = (
        await session.scalars(
            select(News)
            .where(or_(News.site.is_(None), News.site == user.employee.site))
            .order_by(News.published_at.desc())
            .limit(limit)
        )
    ).all()
    return [NewsOut.model_validate(n) for n in rows]


async def secondary_cards(session: AsyncSession, user: CurrentUser, hidden: set[str]) -> list[SecondaryCard]:
    """Блоки признания и кофе - во второстепенной колонке; без модулей их нет."""
    settings = get_settings()
    cards: list[SecondaryCard] = []
    if settings.module_recognition:
        from portal.services.leaders import team_thanks_count

        # Карточку признания, как и кофе, можно скрыть; дашборд руководителя остаётся
        if "recognition" not in hidden:
            year = utcnow().year
            received = (
                await session.scalar(
                    select(func.count())
                    .select_from(Thanks)
                    .where(
                        Thanks.recipient_id == user.id,
                        Thanks.status == "released",
                        extract("year", Thanks.released_at) == year,
                    )
                )
                or 0
            )
            cards.append(
                SecondaryCard(
                    key="recognition",
                    kind="recognition",
                    title="Благодарности",
                    text="Коллега помог с задачей? Отметьте его вклад.",
                    count=int(received),
                    caption=f"в {year} году",
                    hideable=True,
                    action=BannerAction(label="Поблагодарить", url="/thanks/new"),
                )
            )
        if user.is_manager:
            count = await team_thanks_count(session, user)
            if count > 0:
                cards.append(
                    SecondaryCard(
                        key="team",
                        kind="team",
                        title="Команда",
                        text=f"{count} благодарностей за квартал",
                        count=int(count),
                        action=BannerAction(label="Открыть дашборд", url="/team"),
                    )
                )
        # Баланс гранул теперь отдаётся в /me, чтобы шапка показывала его без отдельного запроса.
    if settings.module_coffee and "coffee" not in hidden:
        from portal.services.coffee import current

        state = await current(session, user)
        # Имя партнёра - только у активной пары. Завершённая встреча показывает подсказку:
        # «Поблагодарите коллегу» / «Встреча не состоялась», а не имя уже прошедшей пары.
        active_pair = state.pair is not None and state.pair.status in ("proposed", "scheduled")
        text = (
            f"Ваша пара: {state.pair.partner.fio}" if active_pair and not state.pair.ask_met else state.hint
        )
        cards.append(
            SecondaryCard(
                key="coffee",
                kind="coffee",
                title="Кофе с коллегой",
                text=text,
                caption="15 минут с коллегой из другого подразделения",
                hideable=True,
                action=BannerAction(label="Открыть", url="/coffee"),
            )
        )
    return cards


async def build_home(session: AsyncSession, user: CurrentUser) -> HomeResponse:
    settings_row = await get_settings_row(session, user.id)
    hidden = set(settings_row.hidden_cards or [])
    banners: list[Banner] = []
    for rule in RULES:
        banners.extend(b for b in await rule(session, user) if b.key not in hidden)

    freq = await frequent(session, user)
    recent = (
        await session.scalars(
            select(Ticket).where(Ticket.employee_id == user.id).order_by(Ticket.created_at.desc()).limit(3)
        )
    ).all()
    settings = get_settings()
    await session.commit()
    return HomeResponse(
        search_hint=search_hint(user),
        favorites=await list_favorites(session, user),
        frequent=FrequentOut(
            basis=freq.basis,
            caption=freq.caption,
            items=[
                FrequentItemOut(
                    service=i.service,
                    count=i.count,
                    last_ticket_id=i.last_ticket_id,
                    last_at=i.last_at,
                )
                for i in freq.items
            ],
        ),
        tickets=[to_short(t) for t in recent],
        categories=await list_categories(session, user),
        banners=banners,
        news=await news_for(session, user),
        onboarding=Onboarding(show=not settings_row.onboarding_done, steps=ONBOARDING_STEPS),
        modules=Modules(recognition=settings.module_recognition, coffee=settings.module_coffee),
        secondary=await secondary_cards(session, user, hidden),
    )
