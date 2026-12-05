from dataclasses import dataclass, field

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
