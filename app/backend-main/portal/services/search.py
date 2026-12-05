"""Поиск: релевантность от rag-service, популярность и личная история - свои."""

import asyncio
import logging
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from portal.clock import utcnow
from portal.config import get_settings
from portal.domain.rag import HitOrder
from portal.domain.search import Hit, RankedHit, Weights
from portal.domain.user import CurrentUser
from portal.integrations.gateway.provider import get_gateway
from portal.integrations.rag.provider import get_http_rag
from portal.models import Category, SearchLog, Service
from portal.observability.metrics import RAG_FALLBACKS, SEARCHES
from portal.schemas.catalog import CategoryShort
from portal.schemas.search import (
    ClarificationButton,
    FreeFormOffer,
    SearchResponse,
    SearchResult,
    SuggestItem,
    SuggestResponse,
)
from portal.search.holder import get_index
from portal.search.index import SearchIndex
from portal.search.ranking import rank
from portal.search.text import normalize
from portal.services.catalog import favorite_ids, services_by_ids, to_card, visible_for_bu
from portal.services.stats import history_counts, popularity_map

log = logging.getLogger(__name__)


def weights() -> Weights:
    s = get_settings()
    return Weights(s.search_weight_relevance, s.search_weight_popularity, s.search_weight_history)


def with_exact(hits: list[Hit], exact: list[Hit]) -> list[Hit]:
    """Ответ rag-service по правилам портала: точное совпадение - релевантность 1,0 (ФТ-7).
    Точные совпадения своего индекса добавляются, чтобы новый синоним из словаря работал сразу."""
    merged: dict[int, Hit] = {}
    for hit in [*hits, *exact]:
        relevance = 1.0 if hit.exact else min(max(hit.relevance, 0.0), 1.0)
        current = merged.get(hit.service_id)
        if current is None:
            merged[hit.service_id] = Hit(hit.service_id, relevance, hit.exact, hit.matched_term)
        else:
            current.relevance = max(current.relevance, relevance)
            current.exact = current.exact or hit.exact
            current.matched_term = current.matched_term or hit.matched_term
    # По убыванию релевантности: автоответ берёт первый хит, точное совпадение не должно уйти вниз
    return sorted(merged.values(), key=lambda h: (-h.relevance, not h.exact, h.service_id))


async def find_hits(
    index: SearchIndex, query: str, limit: int, prefix: bool, timeout_s: float
) -> tuple[list[Hit], bool]:
    """Хиты от rag-service; если он не ответил вовремя - по своей базе.
    Второе значение - был ли запасной путь.

    Свой индекс отдаёт запас кандидатов: при равной релевантности на границе выдачи решает оценка ФТ-7.
    """
    settings = get_settings()
    local_limit = max(limit * 4, 20)
    if settings.rag_vector_enabled and not prefix:
        from portal.search import vector as vector_search

        gateway = get_gateway()
        if gateway is not None:
            try:
                hits = await asyncio.wait_for(
                    vector_search.search(index, query, local_limit, gateway, settings.rag_vector_model),
                    timeout=settings.rag_vector_timeout_ms / 1000,
                )
            except TimeoutError:
                hits = None
            if hits:
                # Гибрид: векторный слой не отменяет лексический. Иначе «прнтер» получает
                # пустую выдачу: вектор что-то находит, а точное исправление опечатки теряется.
                lexical = index.search(query, limit=local_limit, prefix=prefix)
                return with_exact([*hits, *lexical], index.exact_hits(query)), False
    rag = get_http_rag()
    if rag is not None:
        try:
            hits = await asyncio.wait_for(rag.search(query, limit, prefix=prefix), timeout=timeout_s)
        except Exception as exc:  # noqa: BLE001
            log.warning("rag-service search failed, using local index: %r", exc)
            RAG_FALLBACKS.labels("suggest" if prefix else "search").inc()
            return index.search(query, limit=local_limit, prefix=prefix), True
        return with_exact(hits, index.exact_hits(query)), False
    return index.search(query, limit=local_limit, prefix=prefix), False


def nearest(ranked: list[RankedHit], limit: int) -> list[RankedHit]:
    """ИИ-2: в выдачу идут limit ближайших по релевантности, порядок внутри них - по оценке ФТ-7."""
    top = sorted(ranked, key=lambda r: (-r.relevance, not r.exact, -r.score, r.service_id))[:limit]
    return sorted(top, key=lambda r: (-r.score, -r.relevance, r.service_id))


async def suggest(session: AsyncSession, user: CurrentUser, query: str) -> SuggestResponse:
    settings = get_settings()
    query = query.strip()
    if len(normalize(query)) < 2:
        return SuggestResponse(query=query, items=[])
    index = await get_index(session)
    hits, _ = await find_hits(
        index, query, settings.search_limit, True, settings.rag_suggest_timeout_ms / 1000
    )
    hits = [h for h in hits if h.relevance >= settings.search_min_relevance]
    services = await services_by_ids(session, [h.service_id for h in hits])
    popularity = await popularity_map(session)
    history = set(await history_counts(session, user.id))
    finance_ids = {sid for sid, s in services.items() if s.is_finance}
    ranked = rank(
        hits,
        popularity,
        history,
        finance_ids,
        user.is_finance_function,
        weights(),
        finance_penalty=settings.finance_penalty,
    )
    ranked = nearest([r for r in ranked if r.service_id in services], settings.search_limit)
    favorites = await favorite_ids(session, user.id)
    items = [
        SuggestItem(
            service=to_card(
                services[r.service_id], popularity, favorites, business_unit=user.employee.business_unit
            ),
            matched_term=r.matched_term,
        )
        for r in ranked
    ]
    SEARCHES.labels("suggest", str(not items).lower()).inc()
    return SuggestResponse(query=query, items=items)


async def popular_services(session: AsyncSession, user: CurrentUser, limit: int = 3) -> list[Service]:
    popularity = await popularity_map(session)
    services = (await session.scalars(select(Service).where(Service.is_active.is_(True)))).all()
    candidates = [
        s for s in services if not s.external_url and visible_for_bu(s, user.employee.business_unit)
    ]
    if not user.is_finance_function:
        candidates = [s for s in candidates if not s.is_finance]
    candidates.sort(key=lambda s: (-popularity.get(s.id, 0.0), s.id))
    return candidates[:limit]


async def hit_order(session: AsyncSession, user: CurrentUser | None, finance_ids: set[int]) -> HitOrder:
    """ИИ-17: карточки для ассистента в порядке выдачи поиска - те же веса ФТ-7, популярность,
    личная история и штраф финансовых услуг для нефинансовой функции. Без сотрудника - без истории."""
    settings = get_settings()
    popularity = await popularity_map(session)
    history = set(await history_counts(session, user.id)) if user is not None else set()
    is_finance = user.is_finance_function if user is not None else False

    def order(hits: list[Hit], limit: int) -> list[Hit]:
        ranked = rank(
            hits,
            popularity,
            history,
            finance_ids,
            is_finance,
            weights(),
            finance_penalty=settings.finance_penalty,
        )
        by_id = {h.service_id: h for h in hits}
        return [by_id[r.service_id] for r in nearest(ranked, limit)]

    return order


async def rank_query(
    session: AsyncSession, user: CurrentUser, index: SearchIndex, query: str
) -> tuple[list[RankedHit], dict[int, Service], dict[int, float], bool]:
    """Выдача поиска без записи в журнал: ранжированные услуги, сами услуги, популярность и
    был ли запасной путь. Пустая выдача (лучшая близость ниже порога, ИИ-3) - пустой список."""
    settings = get_settings()
    hits, used_fallback = await find_hits(
        index, query, settings.search_limit, False, settings.rag_search_timeout_ms / 1000
    )
    hits = [h for h in hits if h.relevance >= settings.search_min_relevance]
    best = max((h.relevance for h in hits), default=0.0)
    if best < settings.search_empty_threshold:
        hits = []

    services = await services_by_ids(session, [h.service_id for h in hits])
    popularity = await popularity_map(session)
    history = set(await history_counts(session, user.id))
    finance_ids = {sid for sid, s in services.items() if s.is_finance}
    ranked = rank(
        hits,
        popularity,
        history,
        finance_ids,
        user.is_finance_function,
        weights(),
        finance_penalty=settings.finance_penalty,
    )
    ranked = nearest([r for r in ranked if r.service_id in services], settings.search_limit)
    return ranked, services, popularity, used_fallback


async def search(
    session: AsyncSession, user: CurrentUser, query: str, sort: str = "relevance", source: str = "search"
) -> SearchResponse:
    settings = get_settings()
    query = query.strip()
    index = await get_index(session)
    ranked, services, popularity, used_fallback = await rank_query(session, user, index, query)
    # «Популярные» меняет порядок внутри той же выдачи
    if sort == "popular":
        ranked.sort(key=lambda r: (-r.popularity, -r.score, r.service_id))
    favorites = await favorite_ids(session, user.id)
    results = [
        SearchResult(
            service=to_card(
                services[r.service_id], popularity, favorites, business_unit=user.employee.business_unit
            ),
            relevance=r.relevance,
            score=r.score,
            exact=r.exact,
            matched_term=r.matched_term,
        )
        for r in ranked
        if r.service_id in services
    ]
    is_empty = not results

    clarifications = index.clarifications_for(query)
    buttons = [
        ClarificationButton(label=o.label, query=o.query, service_id=o.service_id)
        for c in clarifications
        for o in c.options
    ]

    popular: list = []
    free_form = None
    if is_empty:
        popular = [
            to_card(s, popularity, favorites, business_unit=user.employee.business_unit)
            for s in await popular_services(session, user)
        ]
        category_id = index.suggest_category(query)
        category = await session.get(Category, category_id) if category_id else None
        free_form = FreeFormOffer(
            prefill_text=query,
            suggested_category=CategoryShort(id=category.id, code=category.code, name=category.name)
            if category
            else None,
        )

    normalized = normalize(query)[:2000]
    # Смена сортировки и повторная загрузка той же выдачи - тот же поиск, а не новая строка в search_log
    log_row = await session.scalar(
        select(SearchLog)
        .where(
            SearchLog.employee_id == user.id,
            SearchLog.source == source,
            SearchLog.normalized_query == normalized,
            SearchLog.is_empty.is_(is_empty),
            SearchLog.ended_with_ticket.is_(False),
            SearchLog.created_at >= utcnow() - timedelta(minutes=settings.search_session_minutes),
        )
        .order_by(SearchLog.created_at.desc(), SearchLog.id.desc())
        .limit(1)
    )
    if log_row is not None:
        # Время последнего показа: по нему окно повтора и порядок поисков в сессиях отчёта
        log_row.created_at = utcnow()
        await session.commit()
    else:
        log_row = SearchLog(
            employee_id=user.id,
            query=query[:2000],
            normalized_query=normalized,
            source=source,
            results=[
                {"service_id": r.service.id, "score": r.score, "relevance": r.relevance} for r in results
            ],
            is_empty=is_empty,
            used_fallback=used_fallback,
            ended_with_ticket=False,
        )
        session.add(log_row)
        await session.commit()
        SEARCHES.labels(source, str(is_empty).lower()).inc()

    return SearchResponse(
        search_id=log_row.id,
        query=query,
        sort=sort,
        is_empty=is_empty,
        results=results,
        clarifications=buttons,
        clarification_term=clarifications[0].term if clarifications else None,
        popular=popular,
        free_form=free_form,
    )


async def record_click(
    session: AsyncSession, user: CurrentUser, search_id: int, service_id: int
) -> str | None:
    """Записывает выбор услуги. Возвращает текст ошибки для ответа 404 или None."""
    row = await session.get(SearchLog, search_id)
    if row is None or row.employee_id != user.id:
        return "Поиск не найден"
    # Не только выдача: выбрать можно популярную услугу при пустой выдаче или вариант уточнения
    if await session.get(Service, service_id) is None:
        return "Услуга не найдена"
    row.chosen_service_id = service_id
    await session.commit()
    return None
