# Сервисный портал 2.0: бэкенд

Бэкенд по «План_бэкенд_портала.md»: версия 1 (сервисы), версия 2 (признание), версия 3 (кофе-встречи).
Внешние системы (Итилиум, оргструктура/AD, rag-service, SSO) подключены через интерфейсы и работают на заглушках.

Стек: Python 3.12, FastAPI, Pydantic 2, PostgreSQL 15 + SQLAlchemy 2.0 (asyncpg) + Alembic + pg_trgm, Redis,
APScheduler, Docker Compose. OpenAPI-схема - контракт с фронтендом.

## Запуск

Весь стенд (фронтенд, бэкенд, ai-gateway) поднимается из `docker-compose.yml` в корне репозитория - см.
[README в корне](../../README.md). Бэкенд отдельно, без шлюза (Помощник работает по своей базе):

```bash
cp .env.example .env          # поменять SECRET_KEY и INTERNAL_API_KEY
docker compose up -d --build  # db, redis, migrate (миграции + демо-данные), api
```

- Swagger: http://127.0.0.1:8000/api/docs, схема: http://127.0.0.1:8000/api/openapi.json
- Проверка: `curl http://127.0.0.1:8000/health` → `{"status":"ok"}`, готовность БД, Redis и шлюза - `/health/ready`
- Порт api публикуется только на 127.0.0.1. Снаружи - через nginx (`/api/` → `127.0.0.1:8000`).
  `/metrics` (Prometheus) наружу не открывать.

### Данные

- Первый запуск на пустой БД (`DEMO_SEED=true`): оргструктура из `data/demo/*.csv`, каталог из
  `data/catalog/catalog_2025.xlsx` и `portal/seed/catalog_structure.py`, дерево Помощника, новости, демо-заявки,
  благодарности, мерч, кофе-пары.
- Следующие запуски: только миграции. `SYNC_REFERENCE_DATA=true` - при каждом запуске ещё подтягиваются
  оргструктура, каталог и дерево Помощника; заявки и прочие данные пользователей не трогаются. Правки каталога
  через админку для услуг из структуры каталога при этом перезаписываются.
- Вручную (в общем compose сервис называется `backend`, здесь - `api`):

```bash
docker compose exec api python -m portal.cli sync-reference   # справочники из data/ и кода
docker compose exec api python -m portal.cli seed             # всё демо заново
docker compose exec api python -m portal.cli seed --reset     # с очисткой заявок, журналов, благодарностей
```

- Новые данные во время работы - через API: админка каталога и синонимов, заявки, благодарности и т. д.

### Вход в демо

`GET /api/auth/personas` - тестовые персоны, `POST /api/auth/login {"ad_login": "..."}` - вход. Сессия - в cookie
`portal_session` (httpOnly) и в ответе `token` для заголовка `Authorization: Bearer ...`.

| Логин | Персона | Что показывает |
|---|---|---|
| novikova.a | Новичок | Онбординг, баннер «Как подать заявку за 30 секунд», «Частые» по подразделению |
| petrova.m | Финансовая функция | «Частые» из роботов МСФО и ЭДО, «Финансы и учёт» первой, баннер «Заявка ждёт ответа», гранулы |
| kuznetsov.d | Сотрудник с историей | Подсказка по картриджам, «Повторить», кофе-встреча ждёт ответа «Встреча состоялась?» |
| sidorov.a | Руководитель | Дашборд «Команда», «Вклад не описан», выбор лидеров квартала |
| kovalev.n | Руководство | Утверждение лидеров квартала, выбор лидеров года |
| belova.o | Новая бизнес-единица | Фильтр «Только моя бизнес-единица» |
| orlova.e | Администратор HR | Очередь благодарностей с отметками, ручное начисление, итоги квартала |
| zaitseva.o | Администратор мерча | Заказы мерча и их статусы |
| sokolov.i | Администратор портала, 1-я линия | Каталог, синонимы, свободные заявки, отчёты, подбор кофе-пар |

Стаж новичка в `data/demo/employees.csv` задан относительно сегодняшнего дня (`-20d`), поэтому персона не устаревает.
Демо-благодарности раскладываются по прошлому и текущему кварталу от сегодняшней даты.

## Тесты

```bash
INSTALL_DEV=true docker compose build
INSTALL_DEV=true docker compose run --rm api pytest -q
```

Модульные тесты (поиск, итоговая оценка, формы, каталог, правила благодарностей, подбор пар) работают без БД.
API-тесты создают отдельную БД `<имя>_test` и базу Redis 15, накатывают миграции и демо-данные; без PostgreSQL
они пропускаются.

## Команды

`python -m portal.cli <команда>`: `bootstrap`, `migrate`, `seed [--reset]`, `import-catalog`, `import-employees`,
`popularity`, `sync-tickets`, `close-quarter [--quarter 2026-Q4]`, `coffee-match`, `sync-reference`,
`assistant-check "текст"` (запрос Помощнику текущим путём - проверка связки со шлюзом),
`export-openapi [--out openapi.json]`.

## Структура

Раскладка как в ai-gateway: слои в отдельных модулях, в модуле - либо классы, либо функции (классы и функции
в одном файле не смешиваются). Эндпоинты не содержат схем, логика не содержит классов.

```
portal/
  main.py            приложение: request_id, CORS, подключение роутеров
  settings.py        класс Settings (переменные окружения)
  config.py          get_settings()
  dependencies.py    сессия, текущий сотрудник, роли, флаги модулей, внутренний ключ
  exceptions.py      TicketError, RecognitionError, FavoriteError, FormError, PushGone, GatewayError
  clock.py           utcnow()
  db.py, redis_client.py, cli.py
  routers/           эндпоинты (только функции и router)
  schemas/           Pydantic-схемы запросов и ответов
  domain/            dataclass и Protocol, не относящиеся к API: CurrentUser, Hit, AssistRequest, ItiliumTicket ...
  models/            таблицы: сервисы, признание, кофе-встречи
  services/          логика (только функции): каталог, поиск, заявки, главная, Помощник, отчёты, признание, мерч, лидеры, кофе
  search/            index.py (SearchIndex), builders.py, ranking.py, holder.py, text.py
  integrations/      по подпакету на систему: itilium, orgsource, rag, gateway (ai-gateway), push
  observability/     логирование (формат, request_id) и метрики
  jobs/              фоновые задачи APScheduler
  seed/              структура каталога, дерево Помощника, демо-данные
migrations/          Alembic
data/catalog/        «Выгрузка СП 2025_Каталог сервисов.xlsx» (catalog_2025.xlsx)
data/demo/           подразделения, сотрудники, тестовые персоны
docs/                описание API для фронтенда
tests/
```

В подпакете интеграции: `provider.py` - получение клиента по настройкам, `stub_client.py` / `http_client.py` -
реализации, интерфейсы и данные - в `domain/`.

## API (префикс /api)

`openapi.json` в этой папке - снимок схемы для генерации клиента на фронтенде. После правок API обновить:
`docker compose run --rm api python -m portal.cli export-openapi --out /tmp/openapi.json` и забрать файл
(или `GET /api/openapi.json` у запущенного сервиса).

| Группа | Эндпоинты |
|---|---|
| Вход | `GET /auth/personas`, `POST /auth/login`, `POST /auth/logout` |
| Профиль | `GET /me`, `PATCH /me/settings`, `PATCH /me/notification-settings` |
| Главная | `GET /home` (`secondary` - свёрнутые карточки признания, команды и кофе) |
| Каталог | `GET /categories`, `GET /categories/{id}/services?type=&sla=&my_bu=`, `GET /services/{id}` |
| Поиск | `GET /search/suggest?q=`, `GET /search?q=&sort=relevance\|popular`, `POST /search/{id}/click` |
| Заявки | `POST /tickets`, `POST /tickets/free-form`, `GET /tickets/free-form/category?text=`, `GET /tickets?status=&limit=&offset=`, `GET /tickets/{id}`, `POST /tickets/{id}/repeat`, `POST /tickets/{id}/reply` |
| Вложения | `POST /attachments` (до 10 МБ, тип по содержимому), `GET /attachments/{id}` |
| Избранное, частые | `GET /favorites`, `PUT /favorites/{service_id}`, `DELETE /favorites/{service_id}`, `PUT /favorites/order`, `GET /frequent` |
| Помощник | `GET /bot/start`, `POST /bot/message`, `POST /bot/confirm-ticket`, `POST /bot/feedback`, `POST /bot/free-form`, `POST /bot/operator` |
| Уведомления | `GET /notifications`, `POST /notifications/{id}/read`, `POST /notifications/read-all`, `GET /push/vapid-public-key`, `POST /push/subscriptions`, `DELETE /push/subscriptions/{id}` |
| Благодарности | `POST /thanks/check`, `POST /thanks`, `PATCH /thanks/{id}`, `GET /thanks/mine?direction=sent\|received`, `GET /thanks/reasons`, `GET /feed` |
| Коллеги | `GET /employees?q=`, `GET /employees/{id}` (благодарности по кварталам, лидерство, баланс в своём профиле, знакомства) |
| Гранулы | `GET /me/grains` |
| HR | `GET /hr/thanks?status=&flagged_only=`, `POST /hr/thanks/{id}/approve\|return\|reject`, `GET /hr/grains/reasons`, `POST /hr/grains/manual`, `GET /hr/grains/manual`, `POST /hr/quarters/{quarter}/close` |
| Мерч | `GET /merch`, `POST /merch/orders`, `GET /merch/orders`, `GET /merch-admin/orders`, `PATCH /merch-admin/orders/{id}` |
| Команда и лидеры | `GET /team/dashboard?quarter=`, `POST /team/thanks/{id}/request-clarification`, `POST /team/thanks/{id}/exclude`, `GET/POST /team/leaders`, `GET /approvals/leaders`, `POST /approvals/leaders/{id}`, `GET /approvals/year-candidates?year=`, `POST /approvals/year-leaders` |
| Кофе-встречи | `GET/PUT /coffee/profile`, `GET /coffee/current`, `POST /coffee/{pair}/propose-time\|met\|skip\|complain`, `GET/POST /coffee/{pair}/messages`, `POST /coffee/match`, `GET /coffee/complaints` |
| Администрирование | `/admin/categories`, `/admin/services`, `/admin/synonyms` (CRUD), `GET /admin/free-form-tickets`, `POST /admin/tickets/{id}/reclassify` |
| Отчёты | `GET /reports/empty-searches`, `GET /reports/pilot?date_from=&date_to=` |
| Внутренние (X-Internal-Key) | `GET /autoreply/link?text=`, `GET /internal/rag/export` |

Права: сотрудник видит только свои заявки, уведомления, вложения, благодарности и баланс (на чужое - 404).
Каталог правит `portal_admin`; словарь синонимов, свободные заявки и отчёты - `portal_admin` и `first_line`;
очередь благодарностей и ручные начисления - `hr_admin`; заказы мерча - `merch_admin`; дашборд «Команда» -
руководитель (у кого есть подчинённые); утверждение лидеров - вышестоящий руководитель. Решения HR, ручные
начисления, выбор лидеров и правки каталога пишутся в `audit_log`.

Модули признания и кофе-встреч включаются `MODULE_RECOGNITION` и `MODULE_COFFEE`. Выключенный модуль отвечает
404, главная работает без его карточек.

## Логика

**Поиск.** Релевантность берётся у rag-service, если `RAG_MODE=http`. Если он не ответил за 300 мс (подсказки)
или 1,5 с (выдача), или `RAG_MODE=stub`, - поиск по своей базе: нормализация, ё/е, исправление раскладки
(`ghbynth` → `принтер`), опечатки до 2 символов, начальная форма слова (стеммер Snowball), синонимы из карточки
услуги и таблицы `synonym`. Итог: `0,6 × релевантность + 0,3 × популярность + 0,1 × история`, веса в настройках.
Финансовые услуги в топе - только у финансовой функции. Неоднозначные слова («машина», «кулер») дают
кнопки-уточнения. Пустая выдача (лучшая релевантность ниже 0,5) - 3 популярные услуги и свободная форма
с предложенной категорией; запрос попадает в `search_log` и отчёт пустых выдач.

**Популярность.** `ln(1 + обращений за год) / ln(1 + максимум)`. База - обращения 2025 года из выгрузки по старым
темам, слитым в новую услугу (`service_legacy_map`), плюс заявки портала за 365 дней. Пересчёт раз в сутки,
кэш в Redis (без Redis - из БД).

**Каталог.** 10 категорий, 85 услуг, все 103 темы выгрузки 2025 (16 392 обращения) разнесены по новым услугам,
дубли объединены. Темы классификации новой бизнес-единицы тоже в `service_legacy_map` (source `new_bu`).
Внешние ссылки (Портал IDM, вода, авто) - `external_url`, заявка по ним не создаётся.

**Заявки.** Поля проверяются по `form_schema`, поля профиля (`source: profile`) подставляются сами, значения
по умолчанию вычисляются (`$last_year`). Заявка уходит в `ItiliumClient`, номер и срок возвращаются сразу.
Статусы забирает фоновая задача раз в 5 минут; смена статуса - уведомление в портале и push. «Повторить» отдаёт
форму с полями прошлой заявки. В выполненной заявке с известным исполнителем `can_thank_executor` = true.

**Главная.** Правила по порядку: стаж меньше 3 месяцев, заявка в «Запрос данных» / «На проверке», 2+ заявки одной
услуги за 3 месяца. «Частые» - 2+ заявки за 6 месяцев, иначе популярное в подразделении, затем в компании.
Новости - своей площадки и общие. Баннеры и карточку кофе можно скрыть через `hidden_cards`.

**Помощник.** 5 быстрых кнопок, дерево не глубже 2 уровней (`bot_node`), свободный текст - через rag-service
`/assist` или заглушку. Ответ - черновик заявки («Отправить» / «Изменить»), уточняющий вопрос по одному
недостающему полю, ответ из базы знаний с источником или предложение заявки своими словами / оператора.

**Благодарности.** Описание не короче 100 символов. Отправитель и получатель из одного подразделения - отказ,
если отправитель не непосредственный руководитель получателя; руководителю доступно одно основание. Из выполненной
заявки получатель - исполнитель, после кофе-встречи - коллега по паре. Отметки для HR: взаимные благодарности
в квартале, больше 2 одному получателю за квартал, текст похож на другую благодарность или шаблон
(`similarity` pg_trgm ≥ 0,8), больше 5 от отправителя за день. Пороги - в настройках.
Статусы: на согласовании → согласована / возвращена (отправитель правит и отправляет снова) / отклонена →
выдана по итогам квартала. Получатель видит благодарности после выдачи.

**Итоги квартала.** Фоновая задача раз в сутки выдаёт согласованные благодарности прошедших кварталов,
начисляет `GRAINS_PER_THANKS` гранул за каждую и присылает «Итоги квартала: вас поблагодарили N раз».
Повторный запуск ничего не начисляет: начисление за благодарность защищено уникальным индексом. HR может закрыть
квартал вручную: `POST /hr/quarters/{quarter}/close`.

**Гранулы и мерч.** Баланс - сумма по `grain_ledger`. Заказ - одна транзакция с блокировкой строк сотрудника
и товара: одновременные заказы не уводят баланс в минус. Администраторам мерча приходит уведомление с ФИО,
подразделением, площадкой, товаром, размером и номером заказа. Отмена заказа возвращает гранулы и товар.

**Команда и лидеры.** Команда руководителя - прямые подчинённые и его подразделение. Дашборд: благодарности
по сотрудникам, основаниям, подразделениям отправителей; отметка «Вклад не описан» (HR или короткое описание) с
действиями «Запросить уточнение» и «Не учитывать при выборе лидеров». До 3 лидеров квартала уходят на
утверждение вышестоящему руководителю; он же выбирает лидеров года из утверждённых лидеров кварталов.

**Кофе-встречи.** Участие включается вручную. Раз в сутки задача подбирает пары тем, у кого подошёл срок по
частоте и нет активной пары: разные подразделения, один формат, без повторов за 6 месяцев; не получивший пару
получает её первым в следующий раз. Писать можно только своей паре, пока встреча не завершена. После времени
встречи - вопрос «Встреча состоялась?», после «да» можно поблагодарить коллегу. Пропуск и жалоба (уходит HR).
Пара без встречи закрывается через 31 день.

## Внешние системы

| Система | Интерфейс | Сейчас | Переключение |
|---|---|---|---|
| Итилиум | `domain/itilium.py: ItiliumClient`, `integrations/itilium/` | `StubItiliumClient`: своя таблица, сам двигает заявки по этапам раз в `STUB_PROGRESS_MINUTES` | `ITILIUM_MODE=http` + реализация `HttpItiliumClient` |
| Оргструктура | `domain/orgsource.py: OrgSource`, `integrations/orgsource/` | `CsvOrgSource` из `data/demo` | `ORG_SOURCE=ad` + реализация `AdOrgSource` |
| Помощник | `integrations/gateway/`, `integrations/rag/` | `RAG_MODE=gateway`: свой поиск + модель через ai-gateway; при сбое - `StubRagClient` | `RAG_MODE=stub` - без модели; `RAG_MODE=http` - отдельный rag-service |
| SSO | `dependencies.py` | Вход тестовой персоной | `AUTH_MODE=header`: логин из `X-Remote-User`, который ставит SSO-прокси (Kerberos / ADFS). API должен быть доступен только через этот прокси |
| Web Push | `integrations/push.py` | Без ключей VAPID push пишется в лог | `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY` |

### Помощник через ai-gateway

`RAG_MODE=gateway`, `AI_GATEWAY_URL`, `AI_GATEWAY_API_KEY`, `AI_GATEWAY_PROVIDER=local_rag`. Бэкенд находит до 5
карточек и до 3 статей своим поиском, берёт id промпта `portal_assistant` из `GET /api/prompts?source=portal`
шлюза и вызывает `POST /api/complete` с JSON-схемой ответа (услуга - только из кандидатов). Ответ проверяется
ещё раз; поля профиля модель не спрашивает. Ошибка шлюза или модели - ответ по своей базе. Промпт заливает
`python scripts/portal_assistant.py upsert-prompt` шлюза (в общем compose - сервис `gateway-prompt`).

### Контракт rag-service (RAG_MODE=http)

Портал вызывает:

- `POST {RAG_URL}/search` `{"query": "...", "top_k": 5, "prefix": false}` →
  `{"results": [{"service_id": 1, "relevance": 0.93, "exact": false, "matched_term": "впн"}]}`
- `POST {RAG_URL}/assist` `{"message": "...", "history": [{"role": "user", "text": "..."}], "auto_fields": ["fio", ...], "draft": null}` →
  `{"kind": "service|clarify|answer|free_form|not_found", "service_id": 1, "fields": {}, "missing_fields": [], "question": null, "awaiting_field": null, "answer": null, "source": {"type": "kb", "id": 1, "title": "..."}, "suggested_category_id": null}`

Ключ, если задан, - в заголовке `X-API-Key` (`RAG_API_KEY`). Карточки услуг и статьи базы знаний для индекса
rag-service берёт из `GET /api/internal/rag/export` с заголовком `X-Internal-Key`: `service_id` в ответах
rag-service - это id услуг портала.

### Автоответ на письма (вариант A)

Обработчик почты Итилиума вызывает `GET /api/autoreply/link?text=<текст письма>` с `X-Internal-Key` и получает
ссылку на услугу (или на свободную форму с текстом письма), текст автоответа и 3 шага для картинки.

## Фоновые задачи

Включаются `SCHEDULER_ENABLED=true` (в compose включено для api). Блокировки - в Redis, поэтому несколько
экземпляров не выполняют задачу дважды.

| Задача | Когда |
|---|---|
| Статусы заявок из Итилиума | Раз в `STATUS_SYNC_MINUTES` (5) |
| Популярность услуг | Раз в сутки, `POPULARITY_HOUR` (UTC) |
| Оргструктура из OrgSource | Раз в сутки, `ORG_SYNC_HOUR` (UTC) |
| Перестроение индекса поиска | Раз в 5 минут и сразу после правок каталога |
| Итоги квартала | Раз в сутки, `QUARTER_CLOSE_HOUR` (UTC), если включено признание |
| Подбор кофе-пар | Раз в сутки, `COFFEE_MATCH_HOUR` (UTC), если включены кофе-встречи |

## Наблюдаемость

Логи в JSON (`LOG_JSON=true`) с `request_id` (заголовок `X-Request-ID` принимается и возвращается). Метрики
Prometheus на `/metrics`: запросы и время ответа по маршрутам, поиски и пустые выдачи, созданные заявки по каналам,
ответы без rag-service, запуски фоновых задач, push.

## Чего пока нет

- Настоящие клиенты Итилиума, AD и SSO: классы-заготовки бросают `NotImplementedError`, нужны API и доступы.
- Автоответ, вариант B (IMAP + SMTP из портала) и канал «почта» для кофе-встреч: письма только пишутся в лог.
- Чата с оператором нет: «Позвать оператора» создаёт заявку своими словами с текстом диалога на 1-ю линию.
- Регламент гранул, цены мерча и основания ручного начисления - примерные, до утверждения HR (настройки
  `GRAINS_PER_THANKS` и др., список оснований - `MANUAL_REASONS`).
- Начальная форма слова - стеммер, а не полноценная лемматизация; поиск по смыслу - в rag-service.
- Импорт истории обращений из выгрузки Итилиума (CSV, 42 МБ) не делался: история демо-персон задана в
  `portal/seed/importers.py`.
