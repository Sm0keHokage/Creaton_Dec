"""Итоговый порядок выдачи (ФТ-7).

Оценка = w_rel × Релевантность + w_pop × Популярность + w_hist × Личная история.
Популярность = ln(1 + обращений за год) / ln(1 + максимум по каталогу).
Финансовые услуги поднимаются в топ только для финансовой функции (ФТ-17).
"""

import math
from dataclasses import dataclass

from portal.search.index import Hit


@dataclass(frozen=True)
class Weights:
    relevance: float = 0.6
    popularity: float = 0.3
    history: float = 0.1


@dataclass
class RankedHit:
    service_id: int
    relevance: float
    popularity: float
    history: float
    score: float
    exact: bool
    matched_term: str | None


def popularity_from_counts(counts: dict[int, int]) -> dict[int, float]:
    if not counts:
        return {}
    top = max(counts.values())
    if top <= 0:
        return {k: 0.0 for k in counts}
    denominator = math.log1p(top)
    return {k: round(math.log1p(max(v, 0)) / denominator, 4) for k, v in counts.items()}


def score(relevance: float, popularity: float, history: float, weights: Weights) -> float:
    return round(
        weights.relevance * relevance + weights.popularity * popularity + weights.history * history, 4
    )


def rank(
    hits: list[Hit],
    popularity: dict[int, float],
    history_ids: set[int],
    finance_ids: set[int],
    is_finance_employee: bool,
    weights: Weights,
    sort: str = "relevance",
    finance_penalty: float = 0.5,
) -> list[RankedHit]:
    ranked: list[RankedHit] = []
    for hit in hits:
        pop = popularity.get(hit.service_id, 0.0)
        hist = 1.0 if hit.service_id in history_ids else 0.0
        value = score(hit.relevance, pop, hist, weights)
        if hit.service_id in finance_ids and not is_finance_employee and not hit.exact:
            value = round(value * finance_penalty, 4)
        ranked.append(RankedHit(hit.service_id, hit.relevance, pop, hist, value, hit.exact, hit.matched_term))
    if sort == "popular":
        ranked.sort(key=lambda r: (-r.popularity, -r.score, r.service_id))
    else:
        ranked.sort(key=lambda r: (-r.score, -r.relevance, r.service_id))
    return ranked
