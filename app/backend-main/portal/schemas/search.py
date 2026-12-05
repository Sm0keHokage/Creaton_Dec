from pydantic import Field

from portal.schemas.catalog import CategoryShort, ServiceCard
from portal.schemas.common import ApiModel


class SearchResult(ApiModel):
    service: ServiceCard
    relevance: float
    score: float
    exact: bool
    matched_term: str | None = Field(None, description="Строка «найдено по слову ...» (ФТ-8)")


class ClarificationButton(ApiModel):
    label: str
    query: str
    service_id: int | None = None


class FreeFormOffer(ApiModel):
    prefill_text: str
    suggested_category: CategoryShort | None = None


class SearchResponse(ApiModel):
    search_id: int
    query: str
    sort: str
    is_empty: bool
    results: list[SearchResult]
    clarifications: list[ClarificationButton] = []
    clarification_term: str | None = None
    popular: list[ServiceCard] = Field([], description="3 популярные услуги при пустой выдаче (ФТ-9)")
    free_form: FreeFormOffer | None = None
    ask_assistant: bool = True


class SuggestItem(ApiModel):
    service: ServiceCard
    matched_term: str | None = None


class SuggestResponse(ApiModel):
    query: str
    items: list[SuggestItem]
    ask_assistant: bool = Field(True, description="Строка «Спросить помощника» (ФТ-5)")


class SearchClick(ApiModel):
    service_id: int
