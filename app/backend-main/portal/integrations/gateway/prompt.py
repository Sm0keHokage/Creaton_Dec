from typing import Any

from portal.domain.rag import AssistCandidate
from portal.integrations.rag.parsing import parse_answer

FREE_FORM_ID = "free_form"
NO_SOURCE_ID = "none"
# Как поля профиля называются для модели: их она не спрашивает
AUTO_FIELD_LABELS = ["ФИО", "телефон", "подразделение", "бизнес-единица"]
MAX_CARDS = 5
MAX_ARTICLES = 3
MAX_HISTORY = 10


def field_label(field_def: dict[str, Any]) -> str:
    return field_def.get("label", field_def["name"])


def card_fields(candidate: AssistCandidate) -> list[dict[str, Any]]:
    """ИИ-18: поля формы для модели - тип, обязательность, варианты и значение по умолчанию.
    Значение по умолчанию - уже вычисленное, «Система» - из прошлых заявок сотрудника (ИИ-20)."""
    fields = []
    for f in candidate.form_fields:
        if f.get("type") == "file" or f.get("source") == "profile":
            continue
        item: dict[str, Any] = {
            "name": field_label(f),
            "type": f.get("type", "text"),
            "required": bool(f.get("required")),
        }
        if f.get("options"):
            item["options"] = list(f["options"])
        default = candidate.prefill.get(f["name"], f.get("default"))
        if default not in (None, ""):
            item["default"] = default
        fields.append(item)
    return fields


def build_card(candidate: AssistCandidate) -> dict[str, Any]:
    card: dict[str, Any] = {
        "id": str(candidate.service_id),
        "title": candidate.name,
        "category": candidate.category,
        "synonyms": candidate.synonyms[:8],
        "examples": candidate.examples[:5],
        "fields": [] if candidate.external else card_fields(candidate),
    }
    if candidate.external:
        # ИИ-16: карточка-переход - ассистент покажет ссылку, полей нет
        card["link"] = True
    return card


def build_response_schema(cards: list[dict[str, Any]], kb: list[dict[str, Any]]) -> dict[str, Any]:
    # service_id и source_id ограничены найденным: модель не придумает услугу или статью
    service_ids = [c["id"] for c in cards] + [FREE_FORM_ID]
    source_ids = [a["id"] for a in kb] + [NO_SOURCE_ID]
    field_names = sorted({f["name"] for c in cards for f in c["fields"]})
    field_name_schema: dict[str, Any] = {"type": "string"}
    if field_names:
        field_name_schema["enum"] = field_names
    return {
        "type": "object",
        "properties": {
            "intent": {"type": "string", "enum": ["request", "question", "choose"]},
            "service_id": {"type": "string", "enum": service_ids},
            "options": {
                "type": "array",
                "items": {"type": "string", "enum": service_ids},
                "maxItems": 3,
            },
            "filled_fields": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {"name": field_name_schema, "value": {"type": "string"}},
                    "required": ["name", "value"],
                    "additionalProperties": False,
                },
            },
            "missing_fields": {"type": "array", "items": field_name_schema},
            "question": {"type": "string"},
            "answer": {"type": "string"},
            "source_id": {"type": "string", "enum": source_ids},
        },
        "required": [
            "intent",
            "service_id",
            "options",
            "filled_fields",
            "missing_fields",
            "question",
            "answer",
            "source_id",
        ],
        "additionalProperties": False,
    }


def build_complete_request(
    text: str,
    prompt_id: str,
    cards: list[dict[str, Any]],
    kb: list[dict[str, Any]],
    provider: str,
    history: list[dict[str, str]],
    retry_note: str | None = None,
) -> dict[str, Any]:
    messages = [
        {"role": "assistant" if h.get("role") == "bot" else "user", "content": h.get("text", "")}
        for h in history[-MAX_HISTORY:]
        if h.get("text")
    ]
    messages.append({"role": "user", "content": text})
    if retry_note:
        # ИИ-19: повторный запрос - с тем, что не прошло проверку
        messages.append({"role": "user", "content": retry_note})
    return {
        "messages": messages,
        "provider": provider,
        "temperature": 0.1,
        "max_tokens": 600,
        "disable_thinking": True,
        "prompt_id": prompt_id,
        "prompt_variables": {"cards": cards, "kb": kb, "auto_fields": AUTO_FIELD_LABELS},
        "response_format": {
            "type": "json_schema",
            "json_schema": {
                "name": "portal_assistant_answer",
                "schema": build_response_schema(cards, kb),
                "strict": True,
            },
        },
        "source": "portal-backend",
    }


def retry_note(problems: list[str]) -> str:
    return (
        "Предыдущий ответ не прошёл проверку: "
        + "; ".join(problems)
        + ". Ответь заново строго по схеме: услуга и поля - только из карточек, значения - из вариантов."
    )


def _field_problems(item: Any, card: dict[str, Any]) -> list[str]:
    if not isinstance(item, dict):
        return ["элемент filled_fields не объект"]
    by_name = {f["name"]: f for f in card["fields"]}
    name, value = item.get("name"), str(item.get("value", "")).strip()
    field_def = by_name.get(name)
    if field_def is None:
        return [f"поля {name!r} нет в форме услуги {card['id']}"]
    if value and field_def.get("options"):
        # Так же, как ответ сотрудника: «до 1,5 лет» - вариант «Пособие до 1,5 лет»
        try:
            parse_answer({"type": "select", "options": field_def["options"]}, value)
        except ValueError:
            return [f"значение {value!r} поля {name!r} не из вариантов"]
    return []


def check_answer(answer: Any, cards: list[dict[str, Any]], kb: list[dict[str, Any]]) -> list[str]:
    """ИИ-19: услуга из переданных карточек, поля есть в форме этой услуги, значения из допустимых.
    Схему соблюдают не все провайдеры, поэтому ответ проверяется ещё раз."""
    if not isinstance(answer, dict):
        return ["ответ не объект"]
    problems = []
    cards_by_id = {c["id"]: c for c in cards}
    service_id = answer.get("service_id")
    if service_id not in cards_by_id.keys() | {FREE_FORM_ID}:
        problems.append(f"service_id {service_id!r} нет среди кандидатов")
    if answer.get("source_id") not in {a["id"] for a in kb} | {NO_SOURCE_ID}:
        problems.append(f"source_id {answer.get('source_id')!r} нет среди статей")
    intent = answer.get("intent")
    if intent not in {"request", "question", "choose"}:
        problems.append(f"неизвестный intent {intent!r}")
    if intent == "choose":
        options = answer.get("options") or []
        if not isinstance(options, list) or not 2 <= len(options) <= 3:
            problems.append("для выбора услуги нужно 2–3 варианта")
        elif any(option not in cards_by_id for option in options):
            problems.append("вариант выбора не из карточек")
        if not str(answer.get("question") or "").strip():
            problems.append("для выбора услуги нужен вопрос")
    filled = answer.get("filled_fields", [])
    if not isinstance(filled, list):
        problems.append("filled_fields не список")
    elif answer.get("intent") == "request" and service_id in cards_by_id:
        for item in filled:
            problems.extend(_field_problems(item, cards_by_id[service_id]))
    return problems
