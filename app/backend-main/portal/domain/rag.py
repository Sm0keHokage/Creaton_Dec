from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from portal.domain.search import Hit

# ИИ-17: порядок выдачи ФТ-7 (финансовые услуги ниже для нефинансовой функции) до передачи карточек модели.
# Получает хиты и сколько карточек нужно, возвращает ближайшие в порядке выдачи поиска
HitOrder = Callable[[list[Hit], int], list[Hit]]


@dataclass
class AssistCandidate:
    service_id: int
    name: str
    form_fields: list[dict[str, Any]]
    category: str = ""
    synonyms: list[str] = field(default_factory=list)
    examples: list[str] = field(default_factory=list)
    # ИИ-16: карточка-переход - ассистент показывает ссылку, заявка не создаётся
    external: bool = False
    is_finance: bool = False
    # ИИ-20, РК-2: «Система» и «Программа» из прошлых заявок сотрудника по этой услуге
    prefill: dict[str, Any] = field(default_factory=dict)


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
    # поля, которые портал подставляет из профиля сам
    auto_fields: list[str]
    # текущий черновик заявки, если ассистент уже выбрал услугу и ждёт поле
    draft: dict[str, Any] | None = None
    # код бизнес-единицы сотрудника: услуги с другими business_units ассистент не предлагает
    business_unit: str | None = None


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
    # ИИ-13: найденные услуги в порядке показа - [{"service_id", "relevance"}]
    candidates: list[dict[str, Any]] = field(default_factory=list)
    # ИИ-13: как получен ответ - mode, provider, model, model_latency_ms, attempts, fallback, intent
    meta: dict[str, Any] = field(default_factory=dict)


class RagClient(Protocol):
    async def search(self, query: str, limit: int, prefix: bool = False) -> list[Hit]: ...

    async def assist(self, request: AssistRequest) -> AssistResult: ...
