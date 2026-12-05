"""Поиск по названию, синонимам, ключевым словам и примерам услуги.

Это база заглушки rag-service и запасной путь, когда rag-service не ответил вовремя.
Векторного поиска здесь нет: его делает rag-service.
"""

from portal.domain.search import Clarification, ClarificationOption, Hit, Phrase, ServiceDoc
from portal.search.text import (
    STOP_WORDS,
    is_latin_layout_candidate,
    is_typo_of,
    normalize,
    stem,
    switch_layout,
    tokens,
)

# Окончания падежей существительного после основы Snowball: «машину», «машиной», «кулера». Слово той же
# основы с другим хвостом - прилагательное («машинный зал», «машинное обучение»), а не неоднозначный термин
NOUN_ENDINGS = frozenset(
    ", а, я, ы, и, е, у, ю, о, ой, ей, ою, ею, ом, ем, ам, ям, ами, ями, ах, ях, ов, ев, ь, ью".split(", ")
)


class SearchIndex:
    def __init__(
        self, docs: list[ServiceDoc], clarifications: dict[str, list[ClarificationOption]] | None = None
    ):
        self.docs = {d.id: d for d in docs}
        self.vocab: dict[str, str] = {}
        self.exact: dict[str, list[tuple[int, Phrase]]] = {}
        for doc in docs:
            for phrase in doc.phrases:
                for word in phrase.words:
                    self.vocab.setdefault(word, stem(word))
                if phrase.field in ("name", "synonym"):
                    self.exact.setdefault(phrase.text, []).append((doc.id, phrase))
        self.stems = set(self.vocab.values())
        self.clarifications = {normalize(k): v for k, v in (clarifications or {}).items()}
        # Неоднозначное слово узнаётся в любой форме: «машину», «кулера»
        self.clarification_stems = {t: tuple(stem(w) for w in t.split()) for t in self.clarifications}
        # Слова, по которым запрос сам выбирает вариант: название, синонимы и ключевые слова услуги.
        # Примеры и служебные слова («до», «не») не в счёт: «машина до вокзала» - всё ещё неоднозначно
        self.option_stems = {
            o.service_id: {
                stem(w)
                for phrase in self.docs[o.service_id].phrases
                if phrase.field != "example"
                for w in phrase.words
                if self._meaningful(w)
            }
            for options in self.clarifications.values()
            for o in options
            if o.service_id in self.docs
        }

    @staticmethod
    def _meaningful(word: str) -> bool:
        return len(word) > 2 and word not in STOP_WORDS

    @staticmethod
    def _noun_form(word: str, word_stem: str) -> bool:
        return word.startswith(word_stem) and word[len(word_stem) :] in NOUN_ENDINGS

    @staticmethod
    def _same_word(word: str, term_word: str, term_stem: str) -> bool:
        """Слово запроса - форма слова термина, а не прилагательное от той же основы."""
        return not SearchIndex._noun_form(term_word, term_stem) or SearchIndex._noun_form(word, term_stem)

    # --- подготовка запроса ---

    def _known(self, word: str) -> bool:
        return word in self.vocab or stem(word) in self.stems

    def _near_known(self, word: str) -> bool:
        return self._known(word) or any(is_typo_of(word, v) for v in self.vocab)

    def prepare(self, query: str) -> list[str]:
        """Слова запроса после нормализации и исправления раскладки."""
        words: list[str] = []
        for raw in query.lower().split():
            normalized = normalize(raw).split()
            if not normalized and not is_latin_layout_candidate(raw):
                continue
            if normalized and all(self._known(w) for w in normalized):
                words.extend(normalized)
                continue
            if is_latin_layout_candidate(raw):
                switched = normalize(switch_layout(raw)).split()
                if switched and all(self._near_known(w) for w in switched):
                    words.extend(switched)
                    continue
            words.extend(normalized)
        filtered = tokens(" ".join(words))
        return filtered

    # --- сопоставление ---

    def _word_scores(self, word: str, prefix: bool) -> dict[str, float]:
        word_stem = stem(word)
        scores: dict[str, float] = {}
        for vocab_word, vocab_stem in self.vocab.items():
            if vocab_word == word or vocab_stem == word_stem:
                score = 1.0
            elif prefix and len(word) >= 2 and vocab_word.startswith(word):
                score = 0.9
            elif (
                len(word_stem) >= 4
                and len(vocab_stem) >= 4
                and (vocab_stem.startswith(word_stem) or word_stem.startswith(vocab_stem))
            ):
                score = 0.9
            elif is_typo_of(word, vocab_word):
                score = 0.85
            else:
                continue
            scores[vocab_word] = score
        return scores

    def exact_hits(self, query: str, words: list[str] | None = None) -> list[Hit]:
        """Точные совпадения с релевантностью 1,0: полное название или синоним и варианты уточнения."""
        if words is None:
            words = self.prepare(query)
        if not words:
            return []
        hits: dict[int, Hit] = {}
        for text in {" ".join(words), normalize(query)}:
            for service_id, phrase in self.exact.get(text, []):
                term = phrase.original if phrase.field == "synonym" else None
                hits[service_id] = Hit(service_id, 1.0, exact=True, matched_term=term)

        # Неоднозначные слова: обе услуги попадают в выдачу, над ней - кнопки-уточнения
        for clarification in self.clarifications_for_words(words):
            for option in clarification.options:
                if option.service_id is not None and option.service_id in self.docs:
                    hits.setdefault(
                        option.service_id,
                        Hit(option.service_id, 1.0, exact=True, matched_term=clarification.term),
                    )
        return list(hits.values())

    def search(
        self, query: str, limit: int = 5, prefix: bool = False, min_relevance: float = 0.0
    ) -> list[Hit]:
        words = self.prepare(query)
        if not words:
            return []
        hits = {h.service_id: h for h in self.exact_hits(query, words)}

        per_word = [self._word_scores(w, prefix=prefix and i == len(words) - 1) for i, w in enumerate(words)]
        for doc in self.docs.values():
            if doc.id in hits:
                continue
            total = 0.0
            best_phrase: Phrase | None = None
            best_score = 0.0
            for scores in per_word:
                word_best = 0.0
                word_phrase = None
                for vocab_word, score in scores.items():
                    entry = doc.words.get(vocab_word)
                    if entry is None:
                        continue
                    value = score * entry[0]
                    if value > word_best:
                        word_best, word_phrase = value, entry[1]
                total += word_best
                if word_phrase is not None and word_best > best_score:
                    best_score, best_phrase = word_best, word_phrase
            relevance = round(total / len(words), 4)
            if relevance <= 0 or relevance < min_relevance:
                continue
            term = None
            if best_phrase is not None and best_phrase.field != "name":
                term = best_phrase.original
            hits[doc.id] = Hit(doc.id, min(relevance, 1.0), exact=False, matched_term=term)

        ordered = sorted(hits.values(), key=lambda h: (-h.relevance, not h.exact, h.service_id))
        return ordered[:limit]

    def clarifications_for_words(self, words: list[str]) -> list[Clarification]:
        stems = [stem(w) for w in words]
        found: list[Clarification] = []
        for term, options in self.clarifications.items():
            term_stems = self.clarification_stems[term]
            term_words = term.split()
            size = len(term_stems)
            start = next(
                (
                    i
                    for i in range(len(stems) - size + 1)
                    if tuple(stems[i : i + size]) == term_stems
                    and all(self._same_word(words[i + k], term_words[k], term_stems[k]) for k in range(size))
                ),
                None,
            )
            if start is None or not size:
                continue
            rest = [stem(w) for w in words[:start] + words[start + size :] if self._meaningful(w)]
            if not self._resolved(rest, options):
                found.append(Clarification(term=term, options=options))
        return found

    def _resolved(self, rest: list[str], options: list[ClarificationOption]) -> bool:
        """Остальные слова запроса уже выбрали вариант: «виртуальная машина», «кулер для воды»."""
        option_stems = [self.option_stems[o.service_id] for o in options if o.service_id in self.option_stems]
        return any(sum(s in stems for stems in option_stems) == 1 for s in rest)

    def clarifications_for(self, query: str) -> list[Clarification]:
        return self.clarifications_for_words(self.prepare(query))

    def suggest_category(self, query: str) -> int | None:
        hits = self.search(query, limit=3, min_relevance=0.2)
        if not hits:
            return None
        return self.docs[hits[0].service_id].category_id
