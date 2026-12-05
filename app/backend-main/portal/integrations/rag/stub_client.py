from typing import Any

from portal.domain.rag import AssistCandidate, AssistRequest, AssistResult, KbArticle
from portal.domain.search import Hit
from portal.integrations.rag.parsing import extract_values, field_question, parse_answer
from portal.search.index import SearchIndex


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
        candidate: AssistCandidate, values: dict[str, Any], missing: list[str], error: str | None = None
    ) -> AssistResult:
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
