"""Помощник через ai-gateway: кандидатов и статьи находит свой поиск, ответ генерирует модель шлюза.

Шлюз получает промпт portal_assistant (его заливает в шлюз scripts/portal_assistant.py upsert-prompt),
карточки, статьи и поля профиля, а возвращает JSON по схеме: услуга только из кандидатов, заполненные
и недостающие поля, уточняющий вопрос или ответ по статье.
"""

import json
import logging
from typing import Any

from portal.domain.rag import AssistCandidate, AssistRequest, AssistResult, KbArticle
from portal.exceptions import GatewayError
from portal.integrations.gateway.client import GatewayClient
from portal.integrations.gateway.prompt import (
    FREE_FORM_ID,
    MAX_ARTICLES,
    MAX_CARDS,
    NO_SOURCE_ID,
    build_card,
    build_complete_request,
    check_answer,
)
from portal.integrations.rag.parsing import extract_values, parse_answer
from portal.integrations.rag.stub_client import StubRagClient
from portal.search.index import SearchIndex

log = logging.getLogger(__name__)


class GatewayRagClient(StubRagClient):
    """Поиск - свой (как у заглушки), ответ Помощника - от модели через ai-gateway."""

    def __init__(
        self,
        index: SearchIndex,
        candidates: dict[int, AssistCandidate],
        kb: list[KbArticle],
        threshold: float,
        gateway: GatewayClient,
        provider: str,
    ):
        super().__init__(index, candidates, kb, threshold)
        self.gateway = gateway
        self.provider = provider

    def _articles(self, text: str) -> list[KbArticle]:
        words = set(self.index.prepare(text))
        scored = []
        for article in self.kb:
            terms = {w for k in article.keywords + [article.title] for w in self.index.prepare(k)}
            overlap = len(words & terms)
            if overlap:
                scored.append((overlap, article))
        scored.sort(key=lambda item: -item[0])
        return [a for _, a in scored[:MAX_ARTICLES]]

    async def assist(self, request: AssistRequest) -> AssistResult:
        draft = request.draft or {}
        if draft.get("service_id") and draft.get("awaiting_field"):
            # Ответ на уточняющий вопрос по черновику разбирается без модели
            return await super().assist(request)

        text = request.message.strip()
        hits = [
            h
            for h in self.index.search(text, limit=MAX_CARDS * 2, min_relevance=0.2)
            if h.service_id in self.candidates
        ][:MAX_CARDS]
        articles = self._articles(text)
        if not hits and not articles:
            return await super().assist(request)

        candidates = [self.candidates[h.service_id] for h in hits]
        cards = [build_card(c) for c in candidates]
        kb = [{"id": str(a.id), "title": a.title, "text": a.text} for a in articles]
        body = build_complete_request(
            text, await self.gateway.prompt_id(), cards, kb, self.provider, request.history
        )
        data = await self.gateway.complete(body)
        try:
            answer = json.loads(data["content"])
        except (KeyError, TypeError, json.JSONDecodeError) as exc:
            raise GatewayError("модель вернула не JSON") from exc
        problems = check_answer(answer, cards, kb)
        if problems:
            raise GatewayError("; ".join(problems))
        log.info(
            "assistant via gateway: provider=%s model=%s latency=%sms intent=%s service=%s",
            data.get("provider"),
            data.get("model"),
            data.get("latency_ms"),
            answer["intent"],
            answer["service_id"],
        )

        if answer["intent"] == "question":
            if answer["source_id"] != NO_SOURCE_ID:
                article = next(a for a in articles if str(a.id) == answer["source_id"])
                return AssistResult(
                    kind="answer",
                    answer=answer.get("answer") or article.text,
                    source={"type": "bot_node", "id": article.id, "title": article.title},
                )
            return AssistResult(kind="not_found", answer=answer.get("answer") or None)

        if answer["service_id"] == FREE_FORM_ID:
            category = self.index.docs[hits[0].service_id].category_id if hits else None
            return AssistResult(kind="free_form", suggested_category_id=category)

        candidate = next(c for c in candidates if str(c.service_id) == answer["service_id"])
        by_label = {f.get("label", f["name"]): f for f in candidate.form_fields}
        values: dict[str, Any] = {}
        dropped = False
        for item in answer.get("filled_fields") or []:
            field_def = by_label.get(item.get("name"))
            raw = str(item.get("value", "")).strip()
            if field_def is None or not raw:
                continue
            # Модель отдаёт строки: приводим к типу поля так же, как ответ на уточняющий вопрос.
            # Не подошло (не вариант из списка, не дата) - поле спросим у сотрудника
            try:
                values[field_def["name"]] = parse_answer(field_def, raw)
            except ValueError:
                dropped = True
                log.info("gateway value does not fit field %s", field_def["name"])
        values = {**extract_values(text, candidate.form_fields), **values}
        values, missing = self._fill(candidate, "", values, request.auto_fields)
        result = self._service_result(candidate, values, missing)
        # Вопрос модели - о других полях, если её значение отброшено: тогда спрашиваем своим вопросом
        if result.kind == "clarify" and answer.get("question") and not dropped:
            result.question = answer["question"]
        return result
