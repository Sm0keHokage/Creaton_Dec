from typing import Any

from portal.domain.rag import AssistCandidate, AssistRequest, AssistResult, HitOrder, KbArticle
from portal.domain.search import Hit
from portal.integrations.rag.parsing import extract_values, field_question, parse_answer
from portal.search.index import SearchIndex


class StubRagClient:
    """Заглушка rag-service на поиске по своей базе. Модель не вызывается."""

    # Сколько ближайших карточек смотрит ассистент (ИИ-5)
    NEAREST = 5

    def __init__(
        self,
        index: SearchIndex,
        candidates: dict[int, AssistCandidate],
        kb: list[KbArticle],
        threshold: float,
        order: HitOrder | None = None,
    ):
        self.index = index
        self.candidates = candidates
        self.kb = kb
        self.threshold = threshold
        self.order = order

    async def search(self, query: str, limit: int, prefix: bool = False) -> list[Hit]:
        return self.index.search(query, limit=limit, prefix=prefix)

    def _nearest(self, hits: list[Hit], limit: int) -> list[Hit]:
        """ИИ-17: только услуги, доступные сотруднику, и limit ближайших в порядке выдачи ФТ-7."""
        available = [h for h in hits if h.service_id in self.candidates]
        if self.order is None:
            return available[:limit]
        return self.order(available, limit)

    @staticmethod
    def _shown(hits: list[Hit]) -> list[dict[str, Any]]:
        return [{"service_id": h.service_id, "relevance": round(h.relevance, 4)} for h in hits]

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
        # ИИ-20: «Система» из прошлых заявок - до разбора текста, названное сотрудником её заменяет
        values = {**candidate.prefill, **base}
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
                name = draft["awaiting_field"]
                field_def = next((f for f in candidate.form_fields if f["name"] == name), None)
                if field_def is not None:
                    try:
                        values[name] = parse_answer(field_def, text)
                    except ValueError as exc:
                        # Ответ не подходит к типу поля: спрашиваем то же поле ещё раз
                        values.pop(name, None)
                        values, missing = self._fill(candidate, "", values, request.auto_fields)
                        missing = [name, *(m for m in missing if m != name)]
                        return self._service_result(candidate, values, missing, error=str(exc))
                values, missing = self._fill(candidate, "", values, request.auto_fields)
                return self._service_result(candidate, values, missing)

        hits = self.index.search(text, limit=self.NEAREST * 4)
        nearest = self._nearest(hits, self.NEAREST)
        top = next((h for h in nearest if h.relevance >= self.threshold), None)
        article = self._kb_match(text) if top is None else None
        if top is not None:
            candidate = self.candidates[top.service_id]
            values, missing = self._fill(candidate, text, {}, request.auto_fields)
            result = self._service_result(candidate, values, missing)
        elif article is not None:
            result = AssistResult(
                kind="answer",
                answer=article.text,
                source={"type": "bot_node", "id": article.id, "title": article.title},
            )
        elif hits:
            result = AssistResult(
                kind="free_form", suggested_category_id=self.index.docs[hits[0].service_id].category_id
            )
        else:
            result = AssistResult(kind="not_found")
        result.candidates = self._shown(nearest)
        result.meta = {"mode": "stub"}
        return result

    @staticmethod
    def _service_result(
        candidate: AssistCandidate, values: dict[str, Any], missing: list[str], error: str | None = None
    ) -> AssistResult:
        if candidate.external:
            # ИИ-16: карточка-переход - ссылка, полей и заявки нет
            return AssistResult(kind="service", service_id=candidate.service_id)
        if missing:
            field_def = next(f for f in candidate.form_fields if f["name"] == missing[0])
            question = field_question(field_def)
            return AssistResult(
                kind="clarify",
                service_id=candidate.service_id,
                fields=values,
                missing_fields=missing,
                awaiting_field=missing[0],
                question=f"{error}. {question}" if error else question,
            )
        return AssistResult(kind="service", service_id=candidate.service_id, fields=values)
