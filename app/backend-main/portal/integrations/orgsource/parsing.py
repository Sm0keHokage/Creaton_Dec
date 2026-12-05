import re
from datetime import date, timedelta

_RELATIVE = re.compile(r"^-(\d+)d$")


def parse_date(value: str, today: date | None = None) -> date | None:
    """Дата в формате ГГГГ-ММ-ДД или относительно сегодняшнего дня: -45d (для демо-персон)."""
    value = (value or "").strip()
    if not value:
        return None
    match = _RELATIVE.match(value)
    if match:
        return (today or date.today()) - timedelta(days=int(match.group(1)))
    return date.fromisoformat(value)


def _bool(value: str) -> bool:
    return (value or "").strip().lower() in ("1", "true", "да", "yes")
