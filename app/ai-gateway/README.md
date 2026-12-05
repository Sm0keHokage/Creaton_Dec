# ai-gateway

Шлюз к языковым моделям для ассистента Сервисного портала. Принимает запросы от rag-service и отправляет их в локальную модель (Ollama) или во внешние API (Gemini, OpenAI, Anthropic). Поиск по карточкам услуг и базе знаний делает rag-service, шлюз только генерирует ответ.

```
портал -> rag-service -> ai-gateway -> Ollama (local_rag)
                                    -> Gemini / OpenAI / Anthropic (только обезличенные данные)
```

Что умеет:

- единый API `/api/complete` и `/api/stream` для всех провайдеров;
- `provider: "auto"`: если провайдер упал, запрос уходит к следующему (порядок зависит от `priority`);
- промпты хранятся в БД, переменные подставляются через Jinja2, включая списки (`{% for card in cards %}`);
- `response_format`: ответ строго по JSON-схеме;
- `disable_thinking`: отключает рассуждения у моделей, которые их поддерживают;
- админка: промпты, playground, чат с локальной моделью, логи и статистика;
- ключи API, rate limit, circuit breaker, метрики для Prometheus.

## Запуск

Шлюз и Ollama на одной машине.

1. Установить Ollama и скачать модель:
   ```bash
   ollama pull qwen3:4b-instruct-2507-q4_K_M
   ```
   В переменных среды задать `OLLAMA_KEEP_ALIVE=-1` и `OLLAMA_CONTEXT_LENGTH=8192`. Без второй Ollama на картах меньше 24 ГБ берёт контекст 4k, и пять карточек в него не помещаются. Если шлюз запущен на другой машине, нужен ещё `OLLAMA_HOST=0.0.0.0:11434`.

2. Создать `.env`:
   ```bash
   cp .env.example .env
   ```
   Минимум, который нужно поменять:
   ```ini
   LOCAL_RAG_BASE_URL=http://host.docker.internal:11434/v1
   ALLOWED_API_KEYS=<ключ для rag-service>
   ADMIN_PASSWORD=<пароль админки>
   ADMIN_SECRET_TOKEN=<длинная случайная строка>
   DB_PASSWORD=<пароль БД>
   ```
   Ключи внешних API можно не задавать: шлюзу достаточно одного провайдера.

3. Поднять:
   ```bash
   docker compose up -d --build
   ```
   Миграции применяются при старте. Админка открывается на `http://localhost:8100/admin/login`, Swagger на `http://localhost:8100/docs`.

4. Залить промпт ассистента и проверить:
   ```bash
   export AI_GATEWAY_API_KEY=<ключ из ALLOWED_API_KEYS>
   python scripts/portal_assistant.py health
   python scripts/portal_assistant.py upsert-prompt        # выведет id промпта
   python scripts/portal_assistant.py ask "нужна справка 2-ндфл за прошлый год" --prompt-id <id>
   ```
   `ask` отправляет запрос в том же виде, что и rag-service, на тестовых карточках из `prompts/sample_cards.json`.

## Настройки local_rag

| Переменная | По умолчанию | |
|---|---|---|
| `LOCAL_RAG_BASE_URL` | пусто | адрес Ollama с `/v1`; пусто - слот выключен |
| `LOCAL_RAG_DEFAULT_MODEL` | `qwen3:4b-instruct-2507-q4_K_M` | |
| `LOCAL_RAG_TIMEOUT_SECONDS` | 30 | на весь запрос |
| `LOCAL_RAG_CONNECT_TIMEOUT_SECONDS` | 3 | если машина с Ollama выключена, ошибка придёт через это время |
| `LOCAL_RAG_MAX_ATTEMPTS` | 1 | повторы для локальной модели обычно не помогают |
| `LOCAL_RAG_THINKING_CONTROL` | `reasoning_effort` | как отключать рассуждения: `reasoning_effort` (Ollama), `chat_template_kwargs` (vLLM, SGLang), `none` |
| `LOCAL_RAG_IN_AUTO` | false | ставит local_rag первым при `provider: "auto"` |
| `LOCAL_RAG_API_KEY` | пусто | нужен, только если перед Ollama стоит прокси с авторизацией |

## Запрос от rag-service

```json
POST /api/complete
X-API-Key: <ключ>

{
  "provider": "local_rag",
  "prompt_id": "<id промпта portal_assistant>",
  "prompt_variables": {"cards": [...], "kb": [...], "auto_fields": ["ФИО", "телефон"]},
  "messages": [{"role": "user", "content": "текст сотрудника"}],
  "temperature": 0.1,
  "max_tokens": 600,
  "disable_thinking": true,
  "response_format": {
    "type": "json_schema",
    "json_schema": {"name": "portal_assistant_answer", "schema": {...}, "strict": true}
  }
}
```

Схему ответа и тело запроса собирают `build_response_schema()` и `build_complete_request()` из `scripts/portal_assistant.py`, их можно перенести в rag-service как есть. В схеме `service_id` ограничен id найденных карточек и `free_form`, поэтому модель не может вернуть услугу, которой нет среди кандидатов (ИИ-7).

В ответе `content` содержит JSON строкой. Его всё равно стоит проверить (`check_answer()` в том же скрипте), потому что схему соблюдают не все провайдеры:

- Ollama, vLLM, OpenAI получают `response_format` как есть;
- Gemini получает `responseMimeType` и `responseJsonSchema`, на незнакомые ключи схемы отвечает 400;
- Anthropic поле игнорирует;
- OpenAI в режиме `json_object` требует слово «JSON» в сообщениях.

Если `local_rag` недоступен, шлюз отвечает 502 с причиной в `detail`.

### Персональные данные

Запросы с реальными текстами сотрудников отправлять только с `"provider": "local_rag"`. Когда провайдер указан явно, шлюз не переключается на другой, и текст не уйдёт во внешний API (ИИ-10). `provider: "auto"` с Gemini в цепочке подходит только для обезличенных данных. В выгрузке из Итилиума ФИО и телефоны в текстах обращений остаются, её нельзя считать обезличенной.

Порт Ollama 11434 нельзя открывать в интернет, ключи Ollama не проверяет. Если шлюз и Ollama на разных машинах, связывать их через VPN (Tailscale, WireGuard) и в брандмауэре разрешить порт только из подсети VPN.

## API

Все запросы с заголовком `X-API-Key`. Ключи берутся из `ALLOWED_API_KEYS` или из таблицы `api_key`.

| Метод | Путь | |
|---|---|---|
| POST | `/api/complete` | ответ целиком |
| POST | `/api/stream` | ответ через SSE: события `chunk`, `done`, `error` |
| GET | `/api/health` | доступность провайдеров |
| GET/POST/PATCH/DELETE | `/api/prompts` | промпты |
| GET | `/metrics` | метрики Prometheus |

Пример:

```bash
curl -X POST http://localhost:8100/api/complete \
  -H 'X-API-Key: secret-key-1' \
  -H 'Content-Type: application/json' \
  -d '{"messages": [{"role": "user", "content": "Привет"}], "provider": "auto", "priority": "balanced"}'
```

### Промпты

Промпт создаётся в админке или через `/api/prompts`, в запросе передаётся его `prompt_id` и `prompt_variables`. Шлюз рендерит шаблон и ставит его первым сообщением с ролью `system`. Поддерживается и `$var`, и Jinja2 (`{{ var }}`, `{% if %}`, `{% for %}`). Если в шаблоне есть переменная, которую не передали, вернётся 422.

### provider: auto

Порядок провайдеров зависит от `priority`:

- `speed`, `balanced`: Gemini, OpenAI, Anthropic
- `quality`: Anthropic, OpenAI, Gemini
- `cost`: Gemini, Anthropic, OpenAI

Если `LOCAL_RAG_IN_AUTO=true`, local_rag идёт первым в любом порядке. Провайдер, который подряд падает 5 раз, выключается на 60 секунд (circuit breaker).

## Прокси

Если внешние API недоступны напрямую, запросы к ним можно пустить через Xray:

```bash
cp xray.example.json xray.json     # вписать свой сервер и ключи
# в .env: PROXY_ENABLED=true
docker compose --profile proxy up -d
```

Gemini ходит через `curl_cffi` с отпечатком Chrome. `xray.json` в репозиторий не коммитится. Локальная модель всегда идёт напрямую.

## Мониторинг

```bash
docker compose --profile observability up -d
```

Prometheus доступен на `:9090`, Grafana на `:3000`, дашборд лежит в `monitoring/grafana/dashboards`.

## Разработка

Нужен Postgres, адрес задаётся через `DB_*` в `.env` (у контейнера `db` из compose порт наружу не проброшен).

```bash
pip install -r requirements.txt
alembic upgrade head
make dev
```

Тесты не требуют базы и сети, внешние провайдеры замоканы, а для local_rag поднимается фейковый сервер на localhost:

```bash
ENVIRONMENT=test DB_HOST=localhost DB_NAME=t DB_USER=t DB_PASSWORD=t \
ADMIN_PASSWORD=t ADMIN_SECRET_TOKEN=t ALLOWED_API_KEYS=test-key \
OPENAI_API_KEY=test RATE_LIMIT_ENABLED=false \
python -m pytest tests -q
```

### Новый провайдер

1. Класс в `app/gateways/`, наследник `BaseLLMGateway` с методами `complete`, `stream`, `health_check`. Для OpenAI-совместимого API хватит `OpenAIGateway` или `LocalLLMGateway` с другим `base_url`.
2. Значение в `LLMProvider` (`app/schema.py`).
3. Настройки в `app/settings.py`.
4. Регистрация в `get_llm_router()` (`app/dependencies.py`).
5. Если провайдер должен участвовать в `auto`, добавить его в `PRIORITY_ORDERS` (`app/router.py`).
