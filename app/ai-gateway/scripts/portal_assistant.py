"""Проверка ассистента портала через шлюз.

  upsert-prompt   залить prompts/portal_assistant.j2 в шлюз (создаст или обновит)
  ask "текст"     отправить запрос так же, как его шлёт rag-service
  health          статус провайдеров, в первую очередь local_rag
  embed "текст" "текст 2"   векторы через /api/embeddings: модель, размер, близость к первому тексту

Адрес и ключ шлюза: AI_GATEWAY_URL / AI_GATEWAY_API_KEY или --base-url / --api-key.
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

import httpx

ROOT = Path(__file__).resolve().parent.parent
PROMPT_FILE = ROOT / "prompts" / "portal_assistant.j2"
SAMPLE_FILE = ROOT / "prompts" / "sample_cards.json"

PROMPT_NAME = "portal_assistant"
PROMPT_SOURCE = "portal"
PROMPT_VARIABLES = ["cards", "kb", "auto_fields"]

FREE_FORM_ID = "free_form"
NO_SOURCE_ID = "none"


def build_response_schema(cards: List[Dict[str, Any]], kb: List[Dict[str, Any]]) -> Dict[str, Any]:
    # service_id и source_id ограничены тем, что нашёл поиск, так модель не придумает услугу.
    # Поля - список пар name/value, со словарём строгая схема не получается.
    service_ids = [str(card["id"]) for card in cards] + [FREE_FORM_ID]
    source_ids = [str(article["id"]) for article in kb] + [NO_SOURCE_ID]
    # Карточка портала отдаёт все поля формы (fields), старый формат - только обязательные
    field_names = sorted({
        str(name)
        for card in cards
        for name in card.get("required_fields", []) + [f["name"] for f in card.get("fields", [])]
    })
    field_name_schema: Dict[str, Any] = {"type": "string"}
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
                    "properties": {
                        "name": field_name_schema,
                        "value": {"type": "string"},
                    },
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
            "intent", "service_id", "filled_fields", "missing_fields",
            "question", "answer", "source_id",
        ],
        "additionalProperties": False,
    }


def build_complete_request(
        text: str,
        prompt_id: str,
        cards: List[Dict[str, Any]],
        kb: List[Dict[str, Any]],
        auto_fields: List[str],
        provider: str = "local_rag",
        history: List[Dict[str, str]] | None = None,
) -> Dict[str, Any]:
    messages = list(history or []) + [{"role": "user", "content": text}]
    return {
        "messages": messages,
        "provider": provider,
        "temperature": 0.1,
        "max_tokens": 600,
        "disable_thinking": True,
        "prompt_id": prompt_id,
        "prompt_variables": {"cards": cards, "kb": kb, "auto_fields": auto_fields},
        "response_format": {
            "type": "json_schema",
            "json_schema": {
                "name": "portal_assistant_answer",
                "schema": build_response_schema(cards, kb),
                "strict": True,
            },
        },
        "source": "rag-service",
    }


def check_answer(answer: Dict[str, Any], cards: List[Dict[str, Any]], kb: List[Dict[str, Any]]) -> List[str]:
    # схему соблюдают не все провайдеры, поэтому проверяем ответ ещё раз
    problems = []
    allowed_services = {str(c["id"]) for c in cards} | {FREE_FORM_ID}
    allowed_sources = {str(a["id"]) for a in kb} | {NO_SOURCE_ID}
    if answer.get("service_id") not in allowed_services:
        problems.append(f"service_id {answer.get('service_id')!r} нет среди кандидатов")
    if answer.get("source_id") not in allowed_sources:
        problems.append(f"source_id {answer.get('source_id')!r} нет среди статей")
    if answer.get("intent") not in {"request", "question"}:
        problems.append(f"неизвестный intent {answer.get('intent')!r}")
    return problems


def _client(args) -> httpx.Client:
    if not args.api_key:
        sys.exit("Нужен ключ шлюза: --api-key или AI_GATEWAY_API_KEY")
    return httpx.Client(
        base_url=args.base_url.rstrip("/"),
        headers={"X-API-Key": args.api_key},
        timeout=args.timeout,
    )


def cmd_upsert_prompt(args) -> int:
    content = PROMPT_FILE.read_text(encoding="utf-8")
    body = {
        "name": PROMPT_NAME,
        "content": content,
        "description": "Ассистент портала: выбор услуги, уточняющий вопрос, ответ по базе знаний",
        "source": PROMPT_SOURCE,
        "variables": PROMPT_VARIABLES,
    }
    with _client(args) as client:
        listing = client.get("/api/prompts", params={"source": PROMPT_SOURCE})
        listing.raise_for_status()
        existing = next((p for p in listing.json() if p["name"] == PROMPT_NAME), None)
        if existing:
            response = client.patch(f"/api/prompts/{existing['id']}", json=body)
            action = "обновлён"
        else:
            response = client.post("/api/prompts", json=body)
            action = "создан"
        response.raise_for_status()
    prompt = response.json()
    print(f"Промпт {PROMPT_NAME} {action}: {prompt['id']}")
    return 0


def cmd_ask(args) -> int:
    sample = json.loads(Path(args.cards).read_text(encoding="utf-8"))
    cards, kb = sample["cards"], sample.get("kb", [])
    body = build_complete_request(
        args.text, args.prompt_id, cards, kb, sample.get("auto_fields", []),
        provider=args.provider,
    )
    started = time.monotonic()
    with _client(args) as client:
        response = client.post("/api/complete", json=body)
    elapsed = time.monotonic() - started
    if response.status_code >= 400:
        print(f"Ошибка {response.status_code}: {response.text[:500]}")
        return 1

    data = response.json()
    print(f"provider={data['provider']} model={data['model']} "
          f"latency={data['latency_ms']} мс (с сетью {elapsed:.1f} с) "
          f"tokens={(data.get('usage') or {}).get('total_tokens')}")
    try:
        answer = json.loads(data["content"])
    except json.JSONDecodeError:
        print("Модель вернула не JSON:")
        print(data["content"])
        return 1
    print(json.dumps(answer, ensure_ascii=False, indent=2))
    problems = check_answer(answer, cards, kb)
    for problem in problems:
        print(f"ПРОБЛЕМА: {problem}")
    return 1 if problems else 0


def cmd_health(args) -> int:
    with _client(args) as client:
        response = client.get("/api/health")
    response.raise_for_status()
    providers = response.json()["providers"]
    for name, info in providers.items():
        mark = "OK  " if info["available"] else "FAIL"
        print(f"{mark} {name:18} {info['model']:36} {info.get('error') or ''}")
        if info.get("embed_model"):
            print(f"     {'':18} эмбеддинги: {info['embed_model']}")
    if "local_rag" not in providers:
        print("local_rag не настроен: задайте LOCAL_RAG_BASE_URL в .env шлюза")
        return 1
    return 0 if providers["local_rag"]["available"] else 1


def cmd_embed(args) -> int:
    body = {"input": args.texts, "input_type": args.input_type, "provider": "local_rag", "source": "portal-check"}
    started = time.monotonic()
    with _client(args) as client:
        response = client.post("/api/embeddings", json=body)
    elapsed = time.monotonic() - started
    if response.status_code >= 400:
        print(f"Ошибка {response.status_code}: {response.text[:500]}")
        return 1
    data = response.json()
    print(f"model={data['model']} dimensions={data['dimensions']} "
          f"latency={data['latency_ms']} мс (с сетью {elapsed:.2f} с)")
    vectors = data["embeddings"]
    for text, vector in zip(args.texts[1:], vectors[1:]):
        # векторы нормированы: косинусная близость - скалярное произведение
        cosine = sum(a * b for a, b in zip(vectors[0], vector))
        print(f"близость «{args.texts[0]}» и «{text}»: {cosine:.3f}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base-url", default=os.getenv("AI_GATEWAY_URL", "http://localhost:8100"))
    parser.add_argument("--api-key", default=os.getenv("AI_GATEWAY_API_KEY"))
    parser.add_argument("--timeout", type=float, default=60.0)
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("upsert-prompt", help="создать или обновить промпт в шлюзе").set_defaults(func=cmd_upsert_prompt)

    ask = sub.add_parser("ask", help="один запрос ассистента")
    ask.add_argument("text")
    ask.add_argument("--prompt-id", required=True)
    ask.add_argument("--provider", default="local_rag")
    ask.add_argument("--cards", default=str(SAMPLE_FILE), help="JSON с cards, kb, auto_fields")
    ask.set_defaults(func=cmd_ask)

    sub.add_parser("health", help="статус провайдеров").set_defaults(func=cmd_health)

    embed = sub.add_parser("embed", help="векторы текстов через /api/embeddings")
    embed.add_argument("texts", nargs="+")
    embed.add_argument("--input-type", default="query", choices=["query", "document"])
    embed.set_defaults(func=cmd_embed)

    args = parser.parse_args()
    try:
        return args.func(args)
    except httpx.HTTPStatusError as e:
        print(f"Шлюз ответил {e.response.status_code}: {e.response.text[:300]}")
    except httpx.HTTPError as e:
        print(f"Шлюз {args.base_url} недоступен: {type(e).__name__}: {e}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
