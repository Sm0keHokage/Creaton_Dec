"""Модульные тесты поиска: обработка текста, итоговая оценка, сопоставление с каталогом. БД не нужна."""

import pytest

from portal.domain.search import ClarificationOption, Hit, Weights
from portal.search.builders import make_doc
from portal.search.index import SearchIndex
from portal.search.ranking import popularity_from_counts, rank, score
from portal.search.text import is_typo_of, normalize, switch_layout, tokens
from portal.seed.catalog_structure import CLARIFICATIONS, SERVICES


def test_normalize():
    assert normalize("  Ёлка, ПРИНТЕР!!! ") == "елка принтер"
    assert normalize("1c завис") == "1с завис"


def test_layout_switch():
    assert switch_layout("ghbynth") == "принтер"


def test_typos():
    assert is_typo_of("прнтер", "принтер")
    assert is_typo_of("катридж", "картридж")
    assert not is_typo_of("вод", "вода")  # короткие слова - без опечаток


def test_tokens_keep_negation():
    assert tokens("у меня не печатает принтер") == ["не", "печатает", "принтер"]


def test_score_example_from_tz():
    """Пример расчёта для запроса «доступ к папке»: 0,86, 0,46 и 0,48."""
    w = Weights()
    assert score(1.0, 0.85, 0, w) == pytest.approx(0.855)
    assert score(0.6, 0.34, 0, w) == pytest.approx(0.462)
    assert score(0.3, 1.0, 0, w) == pytest.approx(0.48)


def test_popularity_log_scale():
    pop = popularity_from_counts({1: 4338, 2: 1263, 3: 17, 4: 0})
    assert pop[1] == 1.0
    assert 0.84 < pop[2] < 0.86
    assert 0.33 < pop[3] < 0.35
    assert pop[4] == 0.0


def test_rank_popular_does_not_beat_exact_match():
    hits = [Hit(1, 1.0, exact=True), Hit(2, 0.6), Hit(3, 0.3)]
    ranked = rank(hits, {1: 0.85, 2: 0.34, 3: 1.0}, set(), set(), False, Weights())
    assert [r.service_id for r in ranked] == [1, 3, 2]


def test_rank_finance_only_for_finance_function():
    hits = [Hit(1, 0.8), Hit(2, 0.7)]
    pop = {1: 1.0, 2: 0.2}
    assert rank(hits, pop, set(), {1}, False, Weights())[0].service_id == 2
    assert rank(hits, pop, set(), {1}, True, Weights())[0].service_id == 1


def test_rank_history_and_popular_sort():
    hits = [Hit(1, 0.7), Hit(2, 0.7)]
    assert rank(hits, {}, {2}, set(), False, Weights())[0].service_id == 2
    assert rank(hits, {1: 0.9, 2: 0.1}, {2}, set(), False, Weights(), sort="popular")[0].service_id == 1


@pytest.fixture(scope="module")
def index() -> SearchIndex:
    ids = {s["code"]: i for i, s in enumerate(SERVICES, start=1)}
    docs = [
        make_doc(
            ids[s["code"]], s["name"], 1, s.get("synonyms", []), s.get("keywords", []), s.get("examples", [])
        )
        for s in SERVICES
    ]
    clarifications = {
        c["term"]: [ClarificationOption(o["label"], ids[o["service_code"]], o["query"]) for o in c["options"]]
        for c in CLARIFICATIONS
    }
    idx = SearchIndex(docs, clarifications)
    idx.ids = ids  # type: ignore[attr-defined]
    return idx


def top(index: SearchIndex, query: str, **kw) -> list[int]:
    return [h.service_id for h in index.search(query, **kw)]


def test_search_water_exact(index):
    hits = index.search("вода")
    assert hits[0].service_id == index.ids["office_water"]
    assert hits[0].relevance == 1.0


def test_search_ambiguous_machine(index):
    found = top(index, "машина")
    assert index.ids["office_car"] in found and index.ids["tech_vm"] in found
    clar = index.clarifications_for("машина")
    assert [o.label for o in clar[0].options] == ["Автомобиль", "Виртуальная машина"]


def test_search_abbreviation_vpn(index):
    hits = index.search("впн")
    assert hits[0].service_id == index.ids["access_rdp"]
    assert hits[0].matched_term == "впн"


def test_search_typo_printer(index):
    assert index.ids["broken_printer"] in top(index, "прнтер", limit=3)


def test_search_wrong_layout(index):
    assert index.ids["broken_printer"] in top(index, "ghbynth", limit=3)


def test_search_folder_access_full_match(index):
    hits = index.search("доступ к папке")
    assert hits[0].service_id == index.ids["access_folder"]
    assert hits[0].relevance == 1.0


def test_search_phrase_inside_sentence(index):
    assert top(index, "у меня не печатает принтер")[0] == index.ids["broken_printer"]


def test_search_ndfl(index):
    assert top(index, "справка 2ндфл")[0] == index.ids["hr_ndfl"]


def test_suggest_prefix(index):
    assert index.ids["office_water"] in top(index, "во", prefix=True, limit=10)


def test_search_nonsense_is_empty(index):
    assert not [h for h in index.search("квантовый телепорт") if h.relevance >= 0.5]


@pytest.mark.parametrize("query", ["машину", "машины", "заказать машину"])
def test_clarification_in_any_word_form(index, query):
    clar = index.clarifications_for(query)
    assert [o.label for o in clar[0].options] == ["Автомобиль", "Виртуальная машина"]
    found = top(index, query)
    assert index.ids["office_car"] in found and index.ids["tech_vm"] in found


def test_clarification_cooler_word_form(index):
    clar = index.clarifications_for("кулера")
    assert [o.label for o in clar[0].options] == ["Вода для кулера", "Вентилятор компьютера"]


@pytest.mark.parametrize(
    ("query", "other"),
    [
        ("виртуальная машина", "office_car"),
        ("кулер для воды", "broken_hardware"),
        ("вода для кулера", "broken_hardware"),
    ],
)
def test_no_clarification_when_query_already_chooses(index, query, other):
    assert index.clarifications_for(query) == []
    assert not [h for h in index.search(query) if h.service_id == index.ids[other] and h.exact]


def test_no_clarification_without_ambiguous_word(index):
    assert index.clarifications_for("принтер") == []


def test_exact_hits(index):
    water = [h for h in index.exact_hits("Вода") if h.service_id == index.ids["office_water"]]
    assert water and water[0].relevance == 1.0 and water[0].exact
    machine = {h.service_id for h in index.exact_hits("машину")}
    assert machine == {index.ids["office_car"], index.ids["tech_vm"]}
    assert index.exact_hits("квантовый телепорт") == []


class FakeRag:
    def __init__(self, hits: list[Hit]):
        self.hits = hits

    async def search(self, query: str, limit: int, prefix: bool = False) -> list[Hit]:
        return self.hits


async def test_rag_exact_match_gets_full_relevance(index, monkeypatch):
    """rag-service отметил точное совпадение с косинусной близостью 0,93 - по ФТ-7 это 1,0."""
    from portal.services import search as search_service

    water, printer = index.ids["office_water"], index.ids["broken_printer"]
    rag_hits = [Hit(water, 0.93, exact=True), Hit(printer, 0.7)]
    monkeypatch.setattr(search_service, "get_http_rag", lambda: FakeRag(rag_hits))
    hits, fallback = await search_service.find_hits(index, "хочется попить", 5, False, 1.0)
    by_id = {h.service_id: h for h in hits}
    assert not fallback
    assert by_id[water].relevance == 1.0 and by_id[water].exact
    assert by_id[printer].relevance == 0.7 and not by_id[printer].exact
    assert rag_hits[0].relevance == 0.93  # ответ клиента не меняется


async def test_rag_result_gets_portal_dictionary_matches(index, monkeypatch):
    """Синоним из словаря портала находит услугу, даже если rag-service её ещё не знает."""
    from portal.services import search as search_service

    printer = index.ids["broken_printer"]
    monkeypatch.setattr(search_service, "get_http_rag", lambda: FakeRag([Hit(printer, 1.4)]))
    hits, _ = await search_service.find_hits(index, "впн", 5, False, 1.0)
    by_id = {h.service_id: h for h in hits}
    rdp = by_id[index.ids["access_rdp"]]
    assert rdp.relevance == 1.0 and rdp.exact and rdp.matched_term == "впн"
    assert by_id[printer].relevance == 1.0 and not by_id[printer].exact


def test_nearest_five_by_relevance():
    """ИИ-2: популярная услуга с низкой релевантностью не вытесняет из выдачи более близкую."""
    from portal.services.search import nearest

    hits = [Hit(1, 1.0, exact=True), Hit(2, 0.9), Hit(3, 0.9), Hit(4, 0.85), Hit(5, 0.85), Hit(6, 0.4)]
    ranked = rank(hits, {6: 1.0}, {6}, set(), False, Weights())
    assert ranked[0].service_id == 6  # по оценке ФТ-7 она первая
    chosen = nearest(ranked, 5)
    assert [r.service_id for r in chosen] == [1, 2, 3, 4, 5]


def test_with_exact_puts_exact_match_first():
    # Автоответ берёт первый хит: точное совпадение своего индекса не должно остаться за хитом rag-service
    from portal.services.search import with_exact

    merged = with_exact([Hit(1, 0.8), Hit(2, 0.97), Hit(3, 0.93, exact=True)], [Hit(4, 0.4, exact=True)])
    assert [h.service_id for h in merged] == [3, 4, 2, 1]
    assert merged[0].relevance == 1.0


def test_letter_body_drops_signature_and_quote():
    from portal.services.autoreply import AUTO_SUBJECT, letter_body

    letter = "Добрый день! Принтер не печатает.\n--\nС уважением, Иванов И.И., тел. 123-45-67"
    assert letter_body(letter) == "Добрый день! Принтер не печатает."
    assert letter_body("Не работает VPN\n\nС уважением,\nПетров") == "Не работает VPN"
    assert letter_body("Нужен доступ\n> старое письмо") == "Нужен доступ"
    assert AUTO_SUBJECT.match("Автоматический ответ: Re: принтер")
    assert not AUTO_SUBJECT.match("Не печатает принтер")


@pytest.mark.parametrize("query", ["доступ в машинный зал", "машинное обучение", "кулерный блок"])
def test_adjective_is_not_ambiguous_term(index, query):
    # Основа Snowball у «машинный» и «машина» одна, но прилагательное - не «машина»
    assert index.clarifications_for(query) == []


@pytest.mark.parametrize("query", ["нужна машина до вокзала", "еду за машиной"])
def test_service_words_do_not_choose_option(index, query):
    # «до» из примера «машина до аэропорта» не выбирает «Автомобиль»: нужны кнопки
    clar = index.clarifications_for(query)
    assert [o.label for o in clar[0].options] == ["Автомобиль", "Виртуальная машина"]
