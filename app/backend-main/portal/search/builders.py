from portal.domain.search import Phrase, ServiceDoc
from portal.search.text import normalize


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
