import re
from datetime import date, timedelta
from typing import Any

from rapidfuzz import fuzz, process

_YEAR = re.compile(r"\b(20\d{2})\b")
_COPIES = re.compile(r"\b(\d{1,2})\s*(?:экз|копи|штук|шт)")
_NUMBER = re.compile(r"-?\d+(?:[.,]\d+)?")
_NUMBER_WORDS = {
    "один": 1, "одна": 1, "одну": 1, "одно": 1, "два": 2, "две": 2, "три": 3, "четыре": 4, "пять": 5,
    "шесть": 6, "семь": 7, "восемь": 8, "девять": 9, "десять": 10,
}  # fmt: skip
_DATE_ISO = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")
_DATE_DOTS = re.compile(r"\b(\d{1,2})[./](\d{1,2})(?:[./](\d{4}|\d{2}))?\b")
_DATE_WORDS = re.compile(r"\b(\d{1,2})\s+([а-я]+)(?:\s+(\d{4}))?")
_MONTHS = {
    "янв": 1, "фев": 2, "мар": 3, "апр": 4, "май": 5, "мая": 5, "июн": 6, "июл": 7, "авг": 8, "сен": 9,
    "окт": 10, "ноя": 11, "дек": 12,
}  # fmt: skip
_YES = {"да", "yes", "нужно", "нужен", "нужна", "+"}
_NO = {"нет", "no", "не", "-"}
_HINTS = {"date": " (дата, например 15.12.2026)", "number": " (числом)", "checkbox": " (да или нет)"}


def extract_values(text: str, form_fields: list[dict[str, Any]]) -> dict[str, Any]:
    """Простой разбор значений из текста для заглушки: год и число экземпляров."""
    values: dict[str, Any] = {}
    names = {f["name"] for f in form_fields}
    if "year" in names and (m := _YEAR.search(text)):
        values["year"] = int(m.group(1))
    if "copies" in names and (m := _COPIES.search(text.lower())):
        values["copies"] = int(m.group(1))
    return values


def _norm(text: str) -> str:
    return " ".join(text.lower().replace("ё", "е").split()).strip(" .,!;:")


def _match_option(text: str, options: list[str]) -> str:
    wanted = _norm(text)
    normalized = [_norm(o) for o in options]
    for option, norm in zip(options, normalized, strict=True):
        if norm == wanted:
            return option
    if not wanted:
        raise ValueError("Не нашёл такой вариант")
    # «до 1,5 лет» -> «Пособие до 1,5 лет», «3» -> «3 месяца»: ответ совпадает с началом слова варианта
    starts = re.compile(rf"(?:^|\s){re.escape(wanted)}")
    found = [o for o, n in zip(options, normalized, strict=True) if starts.search(n) or n in wanted]
    if len(found) == 1:
        return found[0]
    scored = process.extract(wanted, normalized, scorer=fuzz.WRatio, limit=2)
    if scored and scored[0][1] >= 80 and (len(scored) == 1 or scored[1][1] < scored[0][1]):
        return options[scored[0][2]]
    raise ValueError("Не нашёл такой вариант")


def _parse_number(text: str) -> int | float:
    norm = _norm(text)
    if m := _NUMBER.search(norm):
        number = float(m.group().replace(",", "."))
        return int(number) if number.is_integer() else number
    for word in re.findall(r"[а-я]+", norm):
        if word in _NUMBER_WORDS:
            return _NUMBER_WORDS[word]
    raise ValueError("Нужно число")


def _parse_date(text: str, today: date) -> str:
    norm = _norm(text)
    if "послезавтра" in norm:
        return (today + timedelta(days=2)).isoformat()
    if "завтра" in norm:
        return (today + timedelta(days=1)).isoformat()
    if "сегодня" in norm:
        return today.isoformat()
    year: int | None = None
    if m := _DATE_ISO.search(norm):
        year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
    elif m := _DATE_DOTS.search(norm):
        day, month = int(m.group(1)), int(m.group(2))
        if m.group(3):
            year = int(m.group(3)) + (2000 if len(m.group(3)) == 2 else 0)
    elif m := next((w for w in _DATE_WORDS.finditer(norm) if w.group(2)[:3] in _MONTHS), None):
        day, month = int(m.group(1)), _MONTHS[m.group(2)[:3]]
        year = int(m.group(3)) if m.group(3) else None
    else:
        raise ValueError("Не понял дату")
    try:
        if year is not None:
            return date(year, month, day).isoformat()
        # Год не назван: ближайшая такая дата, не в прошлом
        result = date(today.year, month, day)
        return (result if result >= today else date(today.year + 1, month, day)).isoformat()
    except ValueError as exc:
        raise ValueError("Не понял дату") from exc


def parse_answer(field_def: dict[str, Any], text: str, today: date | None = None) -> Any:
    """Ответ сотрудника на уточняющий вопрос -> значение нужного типа. Не разобрали - ValueError."""
    kind = field_def.get("type", "text")
    text = text.strip()
    if kind == "select" and field_def.get("options"):
        return _match_option(text, field_def["options"])
    if kind == "number":
        return _parse_number(text)
    if kind == "date":
        return _parse_date(text, today or date.today())
    if kind == "checkbox":
        first = (re.findall(r"[a-zа-я]+|[+-]", _norm(text)) or [""])[0]
        if first in _YES:
            return True
        if first in _NO:
            return False
        raise ValueError("Ответьте «да» или «нет»")
    return text


def field_question(field_def: dict[str, Any]) -> str:
    label = field_def.get("label") or field_def["name"]
    if len(label) <= 3:
        # подписи вроде «С» и «По» без кавычек не читаются
        subject = f"поле «{label}»"
    else:
        subject = label if label[1].isupper() else label[0].lower() + label[1:]
    question = f"Уточните, пожалуйста: {subject}{_HINTS.get(field_def.get('type', 'text'), '')}"
    if field_def.get("type") == "select" and field_def.get("options"):
        question += ". Варианты: " + "; ".join(field_def["options"])
    return question
