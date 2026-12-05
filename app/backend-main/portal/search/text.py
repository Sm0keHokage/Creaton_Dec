"""Обработка текста запроса: нормализация, раскладка, начальная форма слова, опечатки."""

import re
from functools import lru_cache

import snowballstemmer
from rapidfuzz.distance import Levenshtein

_stemmer = snowballstemmer.stemmer("russian")

_EN = "qwertyuiop[]asdfghjkl;'zxcvbnm,.`QWERTYUIOP{}ASDFGHJKL:\"ZXCVBNM<>~"
_RU = "йцукенгшщзхъфывапролджэячсмитьбюёЙЦУКЕНГШЩЗХЪФЫВАПРОЛДЖЭЯЧСМИТЬБЮЁ"
_LAYOUT = str.maketrans(_EN, _RU)

_NON_WORD = re.compile(r"[^0-9a-zа-я]+")
_LATIN = re.compile(r"^[a-z\[\];',.`]+$")

# Слова, которые не несут смысла для выбора услуги. «не» оставляем: «не печатает» - другая услуга.
STOP_WORDS = frozenset(
    "в во на и с со к ко по для за о об от у а же ли бы мне меня мой моя мое мои моего нашего наш "
    "нужно нужен нужна нужны надо хочу хотел хотела пожалуйста прошу как что это у меня есть "
    "заявка заявку заявки подать оформить сделать".split()
)


def normalize(text: str) -> str:
    """Регистр, ё -> е, лишние символы и пробелы."""
    text = text.lower().replace("ё", "е")
    # 1c (латинская c) -> 1с
    text = re.sub(r"\b1c\b", "1с", text)
    return _NON_WORD.sub(" ", text).strip()


def switch_layout(word: str) -> str:
    """Слово, набранное в английской раскладке: ghbynth -> принтер."""
    return word.translate(_LAYOUT)


def is_latin_layout_candidate(raw_word: str) -> bool:
    return bool(_LATIN.match(raw_word.lower()))


@lru_cache(maxsize=20000)
def stem(word: str) -> str:
    """Начальная форма слова (упрощённо: основа по стеммеру Snowball)."""
    if len(word) <= 3 or not re.search("[а-я]", word):
        return word
    return _stemmer.stemWord(word)


def tokens(text: str, drop_stop_words: bool = True) -> list[str]:
    words = normalize(text).split()
    if drop_stop_words:
        filtered = [w for w in words if w not in STOP_WORDS]
        return filtered or words
    return words


def max_typos(word: str) -> int:
    """Допустимое число опечаток: короткие слова не исправляем, иначе «вода» становится «годой»."""
    if len(word) >= 8:
        return 2
    if len(word) >= 5:
        return 1
    return 0


def is_typo_of(word: str, candidate: str) -> bool:
    limit = min(max_typos(word), max_typos(candidate))
    if limit == 0 or abs(len(word) - len(candidate)) > limit:
        return False
    return Levenshtein.distance(word, candidate, score_cutoff=limit) <= limit
