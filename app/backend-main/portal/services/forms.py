"""Форма услуги по form_schema: значения по умолчанию, поля профиля, проверка."""

import math
from datetime import date
from typing import Any

from portal.domain.user import CurrentUser
from portal.exceptions import FormError


def resolve_default(value: Any, today: date | None = None) -> Any:
    today = today or date.today()
    if value == "$last_year":
        return today.year - 1
    if value == "$this_year":
        return today.year
    if value == "$today":
        return today.isoformat()
    return value


def resolved_fields(
    schema: dict[str, Any], user: CurrentUser | None, today: date | None = None
) -> list[dict]:
    """Поля формы для фронтенда: значения по умолчанию вычислены, поля профиля заполнены и скрыты."""
    profile = user.profile_values() if user else {}
    result = []
    for f in schema.get("fields", []):
        item = dict(f)
        if f.get("source") == "profile":
            item["value"] = profile.get(f.get("profile_key") or f["name"])
            item["hidden"] = True
        else:
            item["default"] = resolve_default(f.get("default"), today)
            item["hidden"] = False
        for key in ("min", "max"):
            if key in item:
                item[key] = resolve_default(item[key], today)
        result.append(item)
    return result


def _number(field: dict[str, Any], value: Any, today: date | None) -> int | float:
    try:
        number = float(str(value).replace(",", "."))
    except ValueError as exc:
        raise ValueError("Нужно число") from exc
    # nan и inf не число для формы, а JSONB их не примет
    if not math.isfinite(number):
        raise ValueError("Нужно число")
    if field.get("integer") and not number.is_integer():
        raise ValueError("Нужно целое число")
    low = resolve_default(field.get("min"), today)
    high = resolve_default(field.get("max"), today)
    if low is not None and number < low:
        raise ValueError(f"Не меньше {low}")
    if high is not None and number > high:
        raise ValueError(f"Не больше {high}")
    return int(number) if number.is_integer() else number


def _coerce(field: dict[str, Any], value: Any, today: date | None = None) -> Any:
    kind = field.get("type", "text")
    if value is None or value == "":
        return None
    if kind == "number":
        return _number(field, value, today)
    if kind == "date":
        try:
            return date.fromisoformat(str(value)).isoformat()
        except ValueError as exc:
            raise ValueError("Нужна дата в формате ГГГГ-ММ-ДД") from exc
    if kind == "select":
        options = field.get("options") or []
        if options and value not in options:
            raise ValueError("Выберите значение из списка")
        return value
    if kind == "checkbox":
        return bool(value)
    if kind == "file":
        return value
    text = str(value).strip()
    if len(text) > 4000:
        raise ValueError("Слишком длинный текст")
    return text


def validate_fields(
    schema: dict[str, Any], submitted: dict[str, Any], user: CurrentUser, today: date | None = None
) -> dict[str, Any]:
    """Проверка полей заявки. Поля профиля всегда берутся из профиля, а не из запроса."""
    profile = user.profile_values()
    cleaned: dict[str, Any] = {}
    errors: dict[str, str] = {}
    # Поля, которых нет в форме (например, из старой заявки при «Повторить»), отбрасываются
    for field in schema.get("fields", []):
        name = field["name"]
        if field.get("type") == "file":
            continue
        if field.get("source") == "profile":
            cleaned[name] = profile.get(field.get("profile_key") or name)
            continue
        raw = submitted.get(name)
        if raw in (None, ""):
            raw = resolve_default(field.get("default"), today)
        try:
            value = _coerce(field, raw, today)
        except ValueError as exc:
            errors[name] = str(exc)
            continue
        if value in (None, "") and field.get("required"):
            errors[name] = "Обязательное поле"
            continue
        if value not in (None, ""):
            cleaned[name] = value
    if errors:
        raise FormError(errors)
    return cleaned
