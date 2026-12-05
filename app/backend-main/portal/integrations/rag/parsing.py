import re
from typing import Any

_YEAR = re.compile(r"\b(20\d{2})\b")
_COPIES = re.compile(r"\b(\d{1,2})\s*(?:экз|копи|штук|шт)")


def extract_values(text: str, form_fields: list[dict[str, Any]]) -> dict[str, Any]:
    """Простой разбор значений из текста для заглушки: год и число экземпляров."""
    values: dict[str, Any] = {}
    names = {f["name"] for f in form_fields}
    if "year" in names and (m := _YEAR.search(text)):
        values["year"] = int(m.group(1))
    if "copies" in names and (m := _COPIES.search(text.lower())):
        values["copies"] = int(m.group(1))
    return values
