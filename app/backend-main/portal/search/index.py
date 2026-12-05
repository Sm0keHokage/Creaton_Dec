"""Поиск по названию, синонимам, ключевым словам и примерам услуги.

Это база заглушки rag-service и запасной путь, когда rag-service не ответил вовремя (ИИ-11).
Векторного поиска здесь нет: его делает rag-service.
"""

from dataclasses import dataclass, field

from portal.search.text import is_latin_layout_candidate, is_typo_of, normalize, stem, switch_layout, tokens

FIELD_WEIGHTS = {"name": 1.0, "synonym": 1.0, "keyword": 0.85, "example": 0.7}


@dataclass(frozen=True)
class Phrase:
    original: str
    text: str
    words: tuple[str, ...]
    field: str

    @property
    def weight(self) -> float:
        return FIELD_WEIGHTS[self.field]


@dataclass
class ServiceDoc:
    id: int
    name: str
    category_id: int
    phrases: list[Phrase]
    # слово -> (вес поля, фраза) по лучшему полю
    words: dict[str, tuple[float, Phrase]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for phrase in self.phrases:
            for word in phrase.words:
                current = self.words.get(word)
                if current is None or phrase.weight > current[0]:
                    self.words[word] = (phrase.weight, phrase)


@dataclass
class Hit:
    service_id: int
    relevance: float
    exact: bool = False
    matched_term: str | None = None


@dataclass
class ClarificationOption:
    label: str
    service_id: int | None
    query: str


@dataclass
class Clarification:
    term: str
    options: list[ClarificationOption]


def make_phrase(original: str, field_name: str) -> Phrase | None:
    text = normalize(original)
    if not text:
        return None
    return Phrase(original=original.strip(), text=text, words=tuple(text.split()), field=field_name)


def make_doc(
    service_id: int,
    name: str,
    category_id: int,
    synonyms: list[str],
    keywords: list[str],
    examples: list[str],
) -> ServiceDoc:
    phrases: list[Phrase] = []
    for value, field_name in (
        [(name, "name")]
        + [(s, "synonym") for s in synonyms]
        + [(k, "keyword") for k in keywords]
        + [(e, "example") for e in examples]
    ):
        phrase = make_phrase(value, field_name)
        if phrase is not None:
            phrases.append(phrase)
    return ServiceDoc(id=service_id, name=name, category_id=category_id, phrases=phrases)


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

    def search(
        self, query: str, limit: int = 5, prefix: bool = False, min_relevance: float = 0.0
    ) -> list[Hit]:
        words = self.prepare(query)
        if not words:
            return []
        joined = " ".join(words)
        hits: dict[int, Hit] = {}

        # Полное совпадение с названием или синонимом - релевантность 1,0 (ФТ-7)
        for text in {joined, normalize(query)}:
            for service_id, phrase in self.exact.get(text, []):
                term = phrase.original if phrase.field == "synonym" else None
                hits[service_id] = Hit(service_id, 1.0, exact=True, matched_term=term)

        # Неоднозначные слова: обе услуги попадают в выдачу, над ней - кнопки-уточнения (ФТ-8)
        for clarification in self.clarifications_for_words(words):
            for option in clarification.options:
                if option.service_id is not None and option.service_id in self.docs:
                    hits.setdefault(
                        option.service_id,
                        Hit(option.service_id, 1.0, exact=True, matched_term=clarification.term),
                    )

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
        found: list[Clarification] = []
        joined = " ".join(words)
        for term, options in self.clarifications.items():
            if term == joined or term in words or (" " in term and f" {term} " in f" {joined} "):
                found.append(Clarification(term=term, options=options))
        return found

    def clarifications_for(self, query: str) -> list[Clarification]:
        return self.clarifications_for_words(self.prepare(query))

    def suggest_category(self, query: str) -> int | None:
        hits = self.search(query, limit=3, min_relevance=0.2)
        if not hits:
            return None
        return self.docs[hits[0].service_id].category_id
