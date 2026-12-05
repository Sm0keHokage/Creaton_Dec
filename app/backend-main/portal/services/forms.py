"""Форма услуги по form_schema: значения по умолчанию, поля профиля, проверка (ФТ-26, ФТ-10)."""

from datetime import date
from typing import Any

from portal.services.profile import CurrentUser


class FormError(Exception):
    def __init__(self, errors: dict[str, str]):
        super().__init__("Проверьте поля формы")
        self.errors = errors


def resolve_default(value: Any, today: date | None = None) -> Any:
    today = today or date.today()
    if value == "$last_year":
        return today.year - 1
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
            item["value"] = profile.get(f.get("profile_key", f["name"]))
            item["hidden"] = True
        else:
            item["default"] = resolve_default(f.get("default"), today)
            item["hidden"] = False
        result.append(item)
    return result


def _coerce(field: dict[str, Any], value: Any) -> Any:
    kind = field.get("type", "text")
    if value is None or value == "":
        return None
    if kind == "number":
        try:
            number = float(str(value).replace(",", "."))
        except ValueError as exc:
            raise ValueError("Нужно число") from exc
        return int(number) if number.is_integer() else number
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
            cleaned[name] = profile.get(field.get("profile_key", name))
            continue
        raw = submitted.get(name)
        if raw in (None, ""):
            raw = resolve_default(field.get("default"), today)
        try:
            value = _coerce(field, raw)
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
