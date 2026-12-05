"""Векторный поиск по карточкам услуг через /api/embeddings ai-gateway.

Индекс строится из того же SearchIndex, что и лексический поиск: название, синонимы, примеры.
Включён флагом RAG_VECTOR_ENABLED и только для локальной модели эмбеддингов; при ошибке
поиск молча возвращается к лексическому индексу.
"""

import asyncio
import logging
import math
import time
from dataclasses import dataclass

from portal.domain.search import Hit, ServiceDoc
from portal.integrations.gateway.client import GatewayClient
from portal.search.index import SearchIndex

log = logging.getLogger(__name__)

BATCH = 32
FAIL_COOLDOWN_S = 60.0


def _unit(vector: list[float]) -> list[float]:
    norm = math.sqrt(sum(value * value for value in vector))
    return [value / norm for value in vector] if norm else vector


def _text(doc: ServiceDoc) -> str:
    parts = [doc.name]
    seen = {doc.name.lower()}
    for phrase in doc.phrases:
        if phrase.field == "name":
            continue
        value = phrase.original.strip()
        key = value.lower()
        if value and key not in seen:
            seen.add(key)
            parts.append(value)
    return ". ".join(parts)[:2000]


@dataclass
class VectorIndex:
    vectors: dict[int, list[float]]
    model: str

    @classmethod
    async def build(cls, docs: list[ServiceDoc], gateway: GatewayClient, model: str) -> "VectorIndex":
        vectors: dict[int, list[float]] = {}
        model_used = model
        for start in range(0, len(docs), BATCH):
            batch = docs[start : start + BATCH]
            embeddings, model_used = await gateway.embed(
                [_text(doc) for doc in batch], input_type="document", model=model
            )
            for doc, vector in zip(batch, embeddings, strict=True):
                vectors[doc.id] = _unit(vector)
        if not vectors:
            raise ValueError("пустой векторный индекс")
        return cls(vectors=vectors, model=model_used)

    def search(self, query: list[float], limit: int) -> list[Hit]:
        vector = _unit(query)
        scored = []
        for service_id, item in self.vectors.items():
            score = sum(left * right for left, right in zip(vector, item, strict=False))
            if score > 0:
                scored.append((score, service_id))
        scored.sort(key=lambda row: (-row[0], row[1]))
        return [
            Hit(service_id=service_id, relevance=min(max(score, 0.0), 1.0), matched_term="vector")
            for score, service_id in scored[:limit]
        ]


_lock = asyncio.Lock()
_cache: tuple[int, VectorIndex] | None = None
_failed_until = 0.0


async def get_index(index: SearchIndex, gateway: GatewayClient, model: str) -> VectorIndex:
    global _cache
    async with _lock:
        if _cache is not None and _cache[0] == id(index):
            return _cache[1]
        built = await VectorIndex.build(list(index.docs.values()), gateway, model)
        _cache = (id(index), built)
        log.info("vector index built: services=%s model=%s", len(built.vectors), built.model)
        return built


async def search(
    index: SearchIndex, query: str, limit: int, gateway: GatewayClient, model: str
) -> list[Hit] | None:
    """Векторная выдача или None, если модель недоступна: вызывающий идёт в лексический поиск."""
    global _failed_until
    if time.monotonic() < _failed_until:
        return None
    try:
        vector_index = await get_index(index, gateway, model)
        embeddings, _ = await gateway.embed([query], input_type="query", model=model)
        return vector_index.search(embeddings[0], limit)
    except Exception as exc:  # noqa: BLE001 - векторный слой не должен ломать поиск
        _failed_until = time.monotonic() + FAIL_COOLDOWN_S
        log.warning("vector search failed, falling back to lexical: %r", exc)
        return None
