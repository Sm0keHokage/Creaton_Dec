"""rag-service: поиск по смыслу и ИИ-ассистент (План_RAG_и_локальная_модель.md).

Бэкенд портала сам с моделями не работает. Две реализации:
- HttpRagClient - вызовы rag-service по HTTP (контракт описан в README);
- StubRagClient - заглушка: поиск по названию и синонимам из своей базы и простой разбор полей.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from portal.config import get_settings
from portal.search.index import Hit, SearchIndex

log = logging.getLogger(__name__)


@dataclass
class AssistCandidate:
    service_id: int
    name: str
    form_fields: list[dict[str, Any]]


@dataclass
class KbArticle:
    id: int
    title: str
    text: str
    keywords: list[str]


@dataclass
class AssistRequest:
    message: str
    history: list[dict[str, str]]
    # поля, которые портал подставляет из профиля сам (ИИ-9)
    auto_fields: list[str]
    # текущий черновик заявки, если ассистент уже выбрал услугу и ждёт поле
    draft: dict[str, Any] | None = None


@dataclass
class AssistResult:
    # service - услуга выбрана, поля заполнены; clarify - нужен ответ на вопрос;
    # answer - ответ из базы знаний; free_form - заявка своими словами; not_found - ответа нет
    kind: str
    service_id: int | None = None
    fields: dict[str, Any] = field(default_factory=dict)
    missing_fields: list[str] = field(default_factory=list)
    question: str | None = None
    awaiting_field: str | None = None
    answer: str | None = None
    source: dict[str, Any] | None = None
    suggested_category_id: int | None = None


class RagClient(Protocol):
    async def search(self, query: str, limit: int, prefix: bool = False) -> list[Hit]: ...

    async def assist(self, request: AssistRequest) -> AssistResult: ...


class HttpRagClient:
    """POST {RAG_URL}/search и /assist. Таймауты задаются вызывающим кодом."""

    def __init__(self, base_url: str, api_key: str = ""):
        headers = {"X-API-Key": api_key} if api_key else {}
        self.client = httpx.AsyncClient(base_url=base_url.rstrip("/"), headers=headers, timeout=10.0)

    async def search(self, query: str, limit: int, prefix: bool = False) -> list[Hit]:
        response = await self.client.post("/search", json={"query": query, "top_k": limit, "prefix": prefix})
        response.raise_for_status()
        return [
            Hit(
                service_id=int(item["service_id"]),
                relevance=float(item["relevance"]),
                exact=bool(item.get("exact", False)),
                matched_term=item.get("matched_term"),
            )
            for item in response.json().get("results", [])
        ]

    async def assist(self, request: AssistRequest) -> AssistResult:
        response = await self.client.post(
            "/assist",
            json={
                "message": request.message,
                "history": request.history,
                "auto_fields": request.auto_fields,
                "draft": request.draft,
            },
        )
        response.raise_for_status()
        data = response.json()
        return AssistResult(
            kind=data.get("kind", "not_found"),
            service_id=data.get("service_id"),
            fields=data.get("fields") or {},
            missing_fields=data.get("missing_fields") or [],
            question=data.get("question"),
            awaiting_field=data.get("awaiting_field"),
            answer=data.get("answer"),
            source=data.get("source"),
            suggested_category_id=data.get("suggested_category_id"),
        )


_YEAR = re.compile(r"\b(20\d{2})\b")
_COPIES = re.compile(r"\b(\d{1,2})\s*(?:экз|копи|штук|шт)")


def extract_values(text: str, form_fields: list[dict[str, Any]]) -> dict[str, Any]:
    """Простой разбор значений из текста для заглушки: год и число экземпляров."""
    values: dict[str, Any] = {}
    names = {f["name"] for f in form_fields}
    if "year" in names and (m := _YEAR.search(text)):
        values["year"] = int(m.group(1))
    if "copies" in names and (m := _COPIES.search(text.lower())):
        values["copies"] = int(m.group(1))
    return values


class StubRagClient:
    """Заглушка rag-service на поиске по своей базе. Модель не вызывается."""

    def __init__(
        self,
        index: SearchIndex,
        candidates: dict[int, AssistCandidate],
        kb: list[KbArticle],
        threshold: float,
    ):
        self.index = index
        self.candidates = candidates
        self.kb = kb
        self.threshold = threshold

    async def search(self, query: str, limit: int, prefix: bool = False) -> list[Hit]:
        return self.index.search(query, limit=limit, prefix=prefix)

    def _kb_match(self, text: str) -> KbArticle | None:
        words = set(self.index.prepare(text))
        if not words:
            return None
        best: tuple[float, KbArticle | None] = (0.0, None)
        for article in self.kb:
            terms = {w for k in article.keywords for w in self.index.prepare(k)}
            if not terms:
                continue
            overlap = len(words & terms) / len(words)
            if overlap > best[0]:
                best = (overlap, article)
        return best[1] if best[0] >= 0.5 else None

    def _fill(self, candidate: AssistCandidate, text: str, base: dict[str, Any], auto_fields: list[str]):
        values = dict(base)
        values.update(extract_values(text, candidate.form_fields))
        missing = [
            f["name"]
            for f in candidate.form_fields
            if f.get("required")
            and f.get("source") != "profile"
            and f["name"] not in auto_fields
            and values.get(f["name"]) in (None, "")
            and f.get("default") in (None, "")
        ]
        return values, missing

    async def assist(self, request: AssistRequest) -> AssistResult:
        text = request.message.strip()

        # Ответ на уточняющий вопрос по черновику
        draft = request.draft or {}
        if draft.get("service_id") and draft.get("awaiting_field"):
            candidate = self.candidates.get(int(draft["service_id"]))
            if candidate is not None:
                values = dict(draft.get("fields") or {})
                values[draft["awaiting_field"]] = text
                values, missing = self._fill(candidate, "", values, request.auto_fields)
                return self._service_result(candidate, values, missing)

        hits = self.index.search(text, limit=5)
        top = hits[0] if hits else None
        if top is not None and top.relevance >= self.threshold and top.service_id in self.candidates:
            candidate = self.candidates[top.service_id]
            values, missing = self._fill(candidate, text, {}, request.auto_fields)
            return self._service_result(candidate, values, missing)

        article = self._kb_match(text)
        if article is not None:
            return AssistResult(
                kind="answer",
                answer=article.text,
                source={"type": "bot_node", "id": article.id, "title": article.title},
            )

        if hits:
            return AssistResult(
                kind="free_form", suggested_category_id=self.index.docs[hits[0].service_id].category_id
            )
        return AssistResult(kind="not_found")

    @staticmethod
    def _service_result(
        candidate: AssistCandidate, values: dict[str, Any], missing: list[str]
    ) -> AssistResult:
        if missing:
            field_def = next(f for f in candidate.form_fields if f["name"] == missing[0])
            return AssistResult(
                kind="clarify",
                service_id=candidate.service_id,
                fields=values,
                missing_fields=missing,
                awaiting_field=missing[0],
                question=f"Уточните, пожалуйста: {field_def.get('label', missing[0]).lower()}",
            )
        return AssistResult(kind="service", service_id=candidate.service_id, fields=values)


_http_client: HttpRagClient | None = None


def get_http_rag() -> HttpRagClient | None:
    global _http_client
    settings = get_settings()
    if settings.rag_mode != "http" or not settings.rag_url:
        return None
    if _http_client is None:
        _http_client = HttpRagClient(settings.rag_url, settings.rag_api_key)
    return _http_client
