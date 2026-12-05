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


async def build_index(session: AsyncSession) -> SearchIndex:
    services = (await session.scalars(select(Service).where(Service.is_active.is_(True)))).all()
    synonyms = (await session.scalars(select(Synonym))).all()
    by_service: dict[int, list[str]] = {}
    clarifications: dict[str, list[ClarificationOption]] = {}
    for syn in synonyms:
        if syn.needs_clarification:
            clarifications[syn.term] = [
                ClarificationOption(
                    label=o["label"], service_id=o.get("service_id"), query=o.get("query", o["label"])
                )
                for o in syn.clarification_options
            ]
        elif syn.service_id is not None:
            by_service.setdefault(syn.service_id, []).append(syn.term)
    docs = [
        make_doc(
            s.id,
            s.name,
            s.category_id,
            list(s.synonyms or []) + by_service.get(s.id, []),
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
