"""Индекс каталога в памяти процесса. Перестраивается после правок каталога и раз в 5 минут."""

import asyncio
import time

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from portal.domain.search import ClarificationOption
from portal.models import Service, Synonym
from portal.search.builders import make_doc
from portal.search.index import SearchIndex

REBUILD_SECONDS = 300

_index: SearchIndex | None = None
_built_at = 0.0
_version = 0
_built_version = -1
_lock = asyncio.Lock()


def invalidate() -> None:
    global _version
    _version += 1


async def synonyms_by_service(session: AsyncSession) -> dict[int, list[str]]:
    """Словарь синонимов портала (/admin/synonyms) без уточнений: id услуги -> термины."""
    rows = await session.execute(
        select(Synonym.service_id, Synonym.term)
        .where(Synonym.needs_clarification.is_(False), Synonym.service_id.is_not(None))
        .order_by(Synonym.id)
    )
    by_service: dict[int, list[str]] = {}
    for service_id, term in rows:
        by_service.setdefault(service_id, []).append(term)
    return by_service


def service_synonyms(service: Service, by_service: dict[int, list[str]]) -> list[str]:
    """Синонимы карточки и словаря - одни и те же для своего индекса и выгрузки в rag-service."""
    return list(dict.fromkeys([*(service.synonyms or []), *by_service.get(service.id, [])]))


async def build_index(session: AsyncSession) -> SearchIndex:
    services = (await session.scalars(select(Service).where(Service.is_active.is_(True)))).all()
    by_service = await synonyms_by_service(session)
    ambiguous = (
        await session.scalars(
            select(Synonym).where(Synonym.needs_clarification.is_(True)).order_by(Synonym.id)
        )
    ).all()
    clarifications = {
        syn.term: [
            ClarificationOption(
                label=o["label"], service_id=o.get("service_id"), query=o.get("query", o["label"])
            )
            for o in syn.clarification_options
        ]
        for syn in ambiguous
    }
    docs = [
        make_doc(
            s.id,
            s.name,
            s.category_id,
            service_synonyms(s, by_service),
            list(s.keywords or []),
            list(s.examples or []),
        )
        for s in services
    ]
    return SearchIndex(docs, clarifications)


async def get_index(session: AsyncSession) -> SearchIndex:
    global _index, _built_at, _built_version
    fresh = (
        _index is not None and _built_version == _version and time.monotonic() - _built_at < REBUILD_SECONDS
    )
    if fresh:
        assert _index is not None
        return _index
    async with _lock:
        if _index is None or _built_version != _version or time.monotonic() - _built_at >= REBUILD_SECONDS:
            version = _version
            _index = await build_index(session)
            _built_at = time.monotonic()
            _built_version = version
    return _index
