"""Помощник через ai-gateway: кандидатов и статьи находит свой поиск, ответ генерирует модель шлюза.

Шлюз получает промпт portal_assistant (его заливает в шлюз scripts/portal_assistant.py upsert-prompt),
карточки с полями формы, статьи и поля профиля, а возвращает JSON по схеме: услуга только из кандидатов,
заполненные и недостающие поля, уточняющий вопрос или ответ по статье.
"""

import json
import logging
from typing import Any

from portal.domain.rag import AssistCandidate, AssistRequest, AssistResult, HitOrder, KbArticle
from portal.domain.search import Hit
from portal.exceptions import GatewayAnswerError
from portal.integrations.gateway.client import GatewayClient
from portal.integrations.gateway.prompt import (
    FREE_FORM_ID,
    MAX_ARTICLES,
    MAX_CARDS,
    NO_SOURCE_ID,
    build_card,
    build_complete_request,
    check_answer,
    field_label,
    retry_note,
)
from portal.integrations.rag.parsing import extract_values, parse_answer
from portal.integrations.rag.stub_client import StubRagClient
from portal.search.index import SearchIndex

log = logging.getLogger(__name__)


class GatewayRagClient(StubRagClient):
    """Поиск - свой (как у заглушки), ответ Помощника - от модели через ai-gateway."""

    # ИИ-19: ответ не прошёл проверку - один повторный запрос, затем свободная форма
    ANSWER_ATTEMPTS = 2

    def __init__(
        self,
        index: SearchIndex,
        candidates: dict[int, AssistCandidate],
        kb: list[KbArticle],
        threshold: float,
        gateway: GatewayClient,
        provider: str,
        order: HitOrder | None = None,
    ):
        super().__init__(index, candidates, kb, threshold, order)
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

    @staticmethod
    def _checked(data: dict[str, Any], cards: list[dict[str, Any]], kb: list[dict[str, Any]]) -> dict:
        try:
            answer = json.loads(data["content"])
        except (KeyError, TypeError, json.JSONDecodeError) as exc:
            raise GatewayAnswerError(["модель вернула не JSON"]) from exc
        problems = check_answer(answer, cards, kb)
        if problems:
            raise GatewayAnswerError(problems)
        return answer

    async def assist(self, request: AssistRequest) -> AssistResult:
        draft = request.draft or {}
        if draft.get("service_id") and draft.get("awaiting_field"):
            # Ответ на уточняющий вопрос по черновику разбирается без модели
            return await super().assist(request)

        text = request.message.strip()
        hits = self._nearest(self.index.search(text, limit=MAX_CARDS * 4, min_relevance=0.2), MAX_CARDS)
        articles = self._articles(text)
        if not hits and not articles:
            return await super().assist(request)

        candidates = [self.candidates[h.service_id] for h in hits]
        cards = [build_card(c) for c in candidates]
        kb = [{"id": str(a.id), "title": a.title, "text": a.text} for a in articles]
        prompt_id = await self.gateway.prompt_id()
        meta: dict[str, Any] = {"mode": "gateway", "provider": self.provider}
        problems: list[str] = []
        for attempt in range(1, self.ANSWER_ATTEMPTS + 1):
            body = build_complete_request(
                text,
                prompt_id,
                cards,
                kb,
                self.provider,
                request.history,
                retry_note(problems) if problems else None,
            )
            data = await self.gateway.complete(body)
            meta.update(
                provider=data.get("provider") or self.provider,
                model=data.get("model"),
                model_latency_ms=data.get("latency_ms"),
                attempts=attempt,
            )
            try:
                answer = self._checked(data, cards, kb)
                break
            except GatewayAnswerError as exc:
                problems = exc.problems
                log.warning("gateway answer rejected, attempt %s: %s", attempt, exc)
        else:
            # ИИ-19: после повтора - свободная форма с текстом сотрудника
            category = self.index.docs[hits[0].service_id].category_id if hits else None
            return AssistResult(
                kind="free_form",
                suggested_category_id=category,
                candidates=self._shown(hits),
                meta={**meta, "fallback": "invalid_answer", "problems": problems},
            )
        log.info(
            "assistant via gateway: provider=%s model=%s latency=%sms intent=%s service=%s",
            meta["provider"],
            meta["model"],
            meta["model_latency_ms"],
            answer["intent"],
            answer["service_id"],
        )
        result = self._result(answer, text, hits, candidates, articles, request.auto_fields)
        result.candidates = self._shown(hits)
        result.meta = {**meta, "intent": answer["intent"]}
        return result

    def _result(
        self,
        answer: dict[str, Any],
        text: str,
        hits: list[Hit],
        candidates: list[AssistCandidate],
        articles: list[KbArticle],
        auto_fields: list[str],
    ) -> AssistResult:
        if answer["intent"] == "question":
            if answer["source_id"] != NO_SOURCE_ID:
                article = next(a for a in articles if str(a.id) == answer["source_id"])
                return AssistResult(
                    kind="answer",
                    answer=answer.get("answer") or article.text,
                    source={"type": "bot_node", "id": article.id, "title": article.title},
                )
            # ИИ-8: ответ только по базе знаний - текст модели без статьи не показываем
            return AssistResult(kind="not_found")

        if answer["service_id"] == FREE_FORM_ID:
            category = self.index.docs[hits[0].service_id].category_id if hits else None
            return AssistResult(kind="free_form", suggested_category_id=category)

        candidate = next(c for c in candidates if str(c.service_id) == answer["service_id"])
        if candidate.external:
            return self._service_result(candidate, {}, [])
        by_label = {field_label(f): f for f in candidate.form_fields}
        values: dict[str, Any] = {}
        dropped = False
        for item in answer.get("filled_fields") or []:
            field_def = by_label.get(item.get("name"))
            raw = str(item.get("value", "")).strip()
            if field_def is None or not raw:
                continue
            # Модель отдаёт строки: приводим к типу поля так же, как ответ на уточняющий вопрос.
            # Не подошло (не дата, не число) - поле спросим у сотрудника
            try:
                values[field_def["name"]] = parse_answer(field_def, raw)
            except ValueError:
                dropped = True
                log.info("gateway value does not fit field %s", field_def["name"])
        values = {**extract_values(text, candidate.form_fields), **values}
        values, missing = self._fill(candidate, "", values, auto_fields)
        result = self._service_result(candidate, values, missing)
        # Вопрос модели - о других полях, если её значение отброшено: тогда спрашиваем своим вопросом
        if result.kind == "clarify" and answer.get("question") and not dropped:
            result.question = answer["question"]
        return result
