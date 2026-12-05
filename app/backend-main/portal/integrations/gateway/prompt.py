from typing import Any

from portal.domain.rag import AssistCandidate

FREE_FORM_ID = "free_form"
NO_SOURCE_ID = "none"
# Как поля профиля называются для модели: их она не спрашивает
AUTO_FIELD_LABELS = ["ФИО", "телефон", "подразделение", "бизнес-единица"]
MAX_CARDS = 5
MAX_ARTICLES = 3
MAX_HISTORY = 10


def ask_fields(candidate: AssistCandidate) -> list[dict[str, Any]]:
    """Поля, которые модель должна заполнить или спросить: обязательные, без значения по умолчанию."""
    return [
        f
        for f in candidate.form_fields
        if f.get("required") and f.get("type") != "file" and f.get("default") in (None, "")
    ]


def build_card(candidate: AssistCandidate) -> dict[str, Any]:
    return {
        "id": str(candidate.service_id),
        "title": candidate.name,
        "category": candidate.category,
        "synonyms": candidate.synonyms[:8],
        "examples": candidate.examples[:5],
        "required_fields": [f.get("label", f["name"]) for f in ask_fields(candidate)],
    }


def build_response_schema(cards: list[dict[str, Any]], kb: list[dict[str, Any]]) -> dict[str, Any]:
    # service_id и source_id ограничены найденным: модель не придумает услугу или статью
    service_ids = [c["id"] for c in cards] + [FREE_FORM_ID]
    source_ids = [a["id"] for a in kb] + [NO_SOURCE_ID]
    field_names = sorted({name for c in cards for name in c["required_fields"]})
    field_name_schema: dict[str, Any] = {"type": "string"}
    if field_names:
        field_name_schema["enum"] = field_names
    return {
        "type": "object",
        "properties": {
            "intent": {"type": "string", "enum": ["request", "question"]},
            "service_id": {"type": "string", "enum": service_ids},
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
) -> dict[str, Any]:
    messages = [
        {"role": "assistant" if h.get("role") == "bot" else "user", "content": h.get("text", "")}
        for h in history[-MAX_HISTORY:]
        if h.get("text")
    ]
    messages.append({"role": "user", "content": text})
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


def check_answer(answer: dict[str, Any], cards: list[dict[str, Any]], kb: list[dict[str, Any]]) -> list[str]:
    # Схему соблюдают не все провайдеры, поэтому ответ проверяется ещё раз
    problems = []
    if answer.get("service_id") not in {c["id"] for c in cards} | {FREE_FORM_ID}:
        problems.append(f"service_id {answer.get('service_id')!r} нет среди кандидатов")
    if answer.get("source_id") not in {a["id"] for a in kb} | {NO_SOURCE_ID}:
        problems.append(f"source_id {answer.get('source_id')!r} нет среди статей")
    if answer.get("intent") not in {"request", "question"}:
        problems.append(f"неизвестный intent {answer.get('intent')!r}")
    if not isinstance(answer.get("filled_fields", []), list):
        problems.append("filled_fields не список")
    return problems
