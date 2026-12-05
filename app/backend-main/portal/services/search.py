"""Поиск: релевантность от rag-service, популярность и личная история - свои."""

import asyncio
import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from portal.config import get_settings
from portal.domain.search import Hit, Weights
from portal.domain.user import CurrentUser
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
from portal.services.catalog import favorite_ids, services_by_ids, to_card
from portal.services.stats import history_counts, popularity_map

log = logging.getLogger(__name__)


def weights() -> Weights:
    s = get_settings()
    return Weights(s.search_weight_relevance, s.search_weight_popularity, s.search_weight_history)


async def find_hits(
    index: SearchIndex, query: str, limit: int, prefix: bool, timeout_s: float
) -> tuple[list[Hit], bool]:
    """Хиты от rag-service; если он не ответил вовремя - по своей базе.
    Второе значение - был ли запасной путь.

    Свой индекс отдаёт больше кандидатов: при равной релевантности выбор делают популярность и история,
    поэтому обрезка до limit идёт после ранжирования.
    """
    local_limit = max(limit * 4, 20)
    rag = get_http_rag()
    if rag is not None:
        try:
            return await asyncio.wait_for(rag.search(query, limit, prefix=prefix), timeout=timeout_s), False
        except Exception as exc:  # noqa: BLE001
            log.warning("rag-service search failed, using local index: %r", exc)
            RAG_FALLBACKS.labels("suggest" if prefix else "search").inc()
            return index.search(query, limit=local_limit, prefix=prefix), True
    return index.search(query, limit=local_limit, prefix=prefix), False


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
    favorites = await favorite_ids(session, user.id)
    items = [
        SuggestItem(
            service=to_card(services[r.service_id], popularity, favorites), matched_term=r.matched_term
        )
        for r in ranked
        if r.service_id in services
    ][: settings.search_limit]
    SEARCHES.labels("suggest", str(not items).lower()).inc()
    return SuggestResponse(query=query, items=items)


async def popular_services(session: AsyncSession, user: CurrentUser, limit: int = 3) -> list[Service]:
    popularity = await popularity_map(session)
    services = (await session.scalars(select(Service).where(Service.is_active.is_(True)))).all()
    candidates = [s for s in services if not s.external_url]
    if not user.is_finance_function:
        candidates = [s for s in candidates if not s.is_finance]
    candidates.sort(key=lambda s: (-popularity.get(s.id, 0.0), s.id))
    return candidates[:limit]


async def search(
    session: AsyncSession, user: CurrentUser, query: str, sort: str = "relevance", source: str = "search"
) -> SearchResponse:
    settings = get_settings()
    query = query.strip()
    index = await get_index(session)
    hits, used_fallback = await find_hits(
        index, query, settings.search_limit, False, settings.rag_search_timeout_ms / 1000
    )
    hits = [h for h in hits if h.relevance >= settings.search_min_relevance]
    best = max((h.relevance for h in hits), default=0.0)
    is_empty = best < settings.search_empty_threshold
    if is_empty:
        hits = []

    services = await services_by_ids(session, [h.service_id for h in hits])
    popularity = await popularity_map(session)
    history = set(await history_counts(session, user.id))
    finance_ids = {sid for sid, s in services.items() if s.is_finance}
    # Выдача - лучшие по итоговой оценке; «Популярные» меняет порядок внутри той же выдачи
    ranked = rank(
        hits,
        popularity,
        history,
        finance_ids,
        user.is_finance_function,
        weights(),
        finance_penalty=settings.finance_penalty,
    )
    ranked = [r for r in ranked if r.service_id in services][: settings.search_limit]
    if sort == "popular":
        ranked.sort(key=lambda r: (-r.popularity, -r.score, r.service_id))
    favorites = await favorite_ids(session, user.id)
    results = [
        SearchResult(
            service=to_card(services[r.service_id], popularity, favorites),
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
        popular = [to_card(s, popularity, favorites) for s in await popular_services(session, user)]
        category_id = index.suggest_category(query)
        category = await session.get(Category, category_id) if category_id else None
        free_form = FreeFormOffer(
            prefill_text=query,
            suggested_category=CategoryShort(id=category.id, code=category.code, name=category.name)
            if category
            else None,
        )

    log_row = SearchLog(
        employee_id=user.id,
        query=query[:2000],
        normalized_query=normalize(query)[:2000],
        source=source,
        results=[{"service_id": r.service.id, "score": r.score, "relevance": r.relevance} for r in results],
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


async def record_click(session: AsyncSession, user: CurrentUser, search_id: int, service_id: int) -> bool:
    row = await session.get(SearchLog, search_id)
    if row is None or row.employee_id != user.id:
        return False
    row.chosen_service_id = service_id
    await session.commit()
    return True
