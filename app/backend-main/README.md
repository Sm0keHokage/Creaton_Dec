# Сервисный портал 2.0: бэкенд

Бэкенд по «План_бэкенд_портала.md», версия 1 (MVP), этапы 0–8. Внешние системы (Итилиум, оргструктура/AD,
rag-service, SSO) подключены через интерфейсы и работают на заглушках.

Стек: Python 3.12, FastAPI, Pydantic 2, PostgreSQL 15 + SQLAlchemy 2.0 (asyncpg) + Alembic + pg_trgm, Redis,
APScheduler, Docker Compose. OpenAPI-схема - контракт с фронтендом.

## Запуск

```bash
cp .env.example .env          # поменять SECRET_KEY и INTERNAL_API_KEY
docker compose up -d --build  # db, redis, migrate (миграции + демо-данные), api
```

- Swagger: http://127.0.0.1:8000/api/docs, схема: http://127.0.0.1:8000/api/openapi.json
- Проверка: `curl http://127.0.0.1:8000/health` → `{"status":"ok"}`, готовность БД и Redis - `/health/ready`
- Порт api публикуется только на 127.0.0.1. Снаружи - через nginx (`/api/` → `127.0.0.1:8000`).
  `/metrics` (Prometheus) наружу не открывать.

Демо-данные загружаются при первом запуске (`DEMO_SEED=true`, если в БД нет услуг). Повторно, с очисткой заявок
и журналов:

```bash
docker compose run --rm api python -m portal.cli seed --reset
```

### Вход в демо

`GET /api/auth/personas` - тестовые персоны, `POST /api/auth/login {"ad_login": "..."}` - вход. Сессия - в cookie
`portal_session` (httpOnly) и в ответе `token` для заголовка `Authorization: Bearer ...`.

| Логин | Персона | Что показывает |
|---|---|---|
| novikova.a | Новичок | Онбординг, баннер «Как подать заявку за 30 секунд», «Частые» по подразделению (Э-2) |
| petrova.m | Финансовая функция | «Частые» из роботов МСФО и ЭДО, «Финансы и учёт» первой, баннер «Заявка ждёт ответа» (Э-1) |
| kuznetsov.d | Сотрудник с историей | Подсказка по картриджам, «Повторить» продление учётки подрядчику (Э-12) |
| sidorov.a | Руководитель | `is_manager` в профиле |
| belova.o | Новая бизнес-единица | Фильтр «Только моя бизнес-единица» (Э-11) |
| orlova.e | Администратор HR | Роль `hr_admin` (очередь HR - версия 2) |
| sokolov.i | Администратор портала, 1-я линия | Каталог, синонимы, свободные заявки, отчёты |

Стаж новичка в `data/demo/employees.csv` задан относительно сегодняшнего дня (`-20d`), поэтому персона не устаревает.

## Тесты

```bash
INSTALL_DEV=true docker compose build
INSTALL_DEV=true docker compose run --rm api pytest -q
```

Модульные тесты (поиск, оценка ФТ-7, формы, структура каталога) работают без БД. API-тесты создают отдельную БД
`<имя>_test` и базу Redis 15, накатывают миграции и демо-данные; без PostgreSQL они пропускаются.

## Команды

`python -m portal.cli <команда>`: `bootstrap`, `migrate`, `seed [--reset]`, `import-catalog`, `import-employees`,
`popularity`, `sync-tickets`, `export-openapi [--out openapi.json]`.

## Структура

```
portal/
  main.py            приложение, request_id, метрики, CORS
  config.py          настройки (переменные окружения)
  models/            таблицы версии 1 (раздел 2 плана)
  api/               эндпоинты (раздел 3 плана)
  services/          логика: каталог, поиск, заявки, главная, Помощник, отчёты
  search/            обработка текста, индекс по своей базе, формула ФТ-7
  integrations/      Итилиум, оргструктура, rag-service, Web Push: интерфейс + заглушка
  jobs/              фоновые задачи APScheduler
  seed/              структура каталога, дерево Помощника, импорт демо-данных
migrations/          Alembic
data/catalog/        «Выгрузка СП 2025_Каталог сервисов.xlsx» (catalog_2025.xlsx)
data/demo/           подразделения, сотрудники, тестовые персоны
tests/
```

## API (префикс /api)

`openapi.json` в этой папке - снимок схемы для генерации клиента на фронтенде. После правок API обновить:
`docker compose run --rm api python -m portal.cli export-openapi --out /tmp/openapi.json` и забрать файл
(или `GET /api/openapi.json` у запущенного сервиса).

| Группа | Эндпоинты |
|---|---|
| Вход | `GET /auth/personas`, `POST /auth/login`, `POST /auth/logout` |
| Профиль | `GET /me`, `PATCH /me/settings`, `PATCH /me/notification-settings` |
| Главная | `GET /home` |
| Каталог | `GET /categories`, `GET /categories/{id}/services?type=&sla=&my_bu=`, `GET /services/{id}` |
| Поиск | `GET /search/suggest?q=`, `GET /search?q=&sort=relevance\|popular`, `POST /search/{id}/click` |
| Заявки | `POST /tickets`, `POST /tickets/free-form`, `GET /tickets/free-form/category?text=`, `GET /tickets?status=&limit=&offset=`, `GET /tickets/{id}`, `POST /tickets/{id}/repeat`, `POST /tickets/{id}/reply` |
| Вложения | `POST /attachments` (до 10 МБ, тип по содержимому), `GET /attachments/{id}` |
| Избранное | `GET /favorites`, `PUT /favorites/{service_id}`, `DELETE /favorites/{service_id}`, `PUT /favorites/order` |
| Частые | `GET /frequent` |
| Помощник | `GET /bot/start`, `POST /bot/message`, `POST /bot/confirm-ticket`, `POST /bot/feedback`, `POST /bot/free-form`, `POST /bot/operator` |
| Уведомления | `GET /notifications`, `POST /notifications/{id}/read`, `POST /notifications/read-all`, `GET /push/vapid-public-key`, `POST /push/subscriptions`, `DELETE /push/subscriptions/{id}` |
| Администрирование | `/admin/categories`, `/admin/services`, `/admin/synonyms` (CRUD), `GET /admin/free-form-tickets`, `POST /admin/tickets/{id}/reclassify` |
| Отчёты | `GET /reports/empty-searches`, `GET /reports/pilot?date_from=&date_to=` |
| Внутренние (X-Internal-Key) | `GET /autoreply/link?text=`, `GET /internal/rag/export` |

Права: сотрудник видит только свои заявки, уведомления и вложения (на чужие - 404). Каталог правит `portal_admin`,
словарь синонимов, свободные заявки и отчёты - `portal_admin` и `first_line`. Изменения пишутся в `audit_log`.

Постраничная выдача (`items`, `total`, `limit`, `offset`) - «Мои заявки», уведомления, админские списки.
Каталог отдаётся с `Cache-Control: private, max-age=60`.

## Логика

**Поиск (ФТ-5...ФТ-11).** Релевантность берётся у rag-service, если `RAG_MODE=http`. Если он не ответил
за 300 мс (подсказки) или 1,5 с (выдача), или `RAG_MODE=stub`, - поиск по своей базе: нормализация, ё/е,
исправление раскладки (`ghbynth` → `принтер`), опечатки до 2 символов, начальная форма слова (стеммер Snowball),
синонимы из карточки услуги и таблицы `synonym`. Итог: `0,6 × релевантность + 0,3 × популярность + 0,1 × история`,
веса в настройках. Финансовые услуги в топе - только у финансовой функции. Неоднозначные слова («машина», «кулер»)
дают кнопки-уточнения. Пустая выдача (лучшая релевантность ниже 0,5) - 3 популярные услуги и свободная форма
с предложенной категорией; запрос попадает в `search_log` и отчёт пустых выдач.

**Популярность.** `ln(1 + обращений за год) / ln(1 + максимум)`. База - обращения 2025 года из выгрузки
по старым темам, слитым в новую услугу (`service_legacy_map`), плюс заявки портала за 365 дней. Пересчёт раз
в сутки, кэш в Redis (без Redis - из БД).

**Каталог.** 10 категорий из ТЗ 5.3, 85 услуг, все 103 темы выгрузки 2025 (16 392 обращения) разнесены по новым
услугам, дубли объединены. Темы классификации новой бизнес-единицы тоже в `service_legacy_map` (source `new_bu`).
Внешние ссылки (Портал IDM, вода, авто) - `external_url`, заявка по ним не создаётся.

**Заявки.** Поля проверяются по `form_schema`, поля профиля (`source: profile`) подставляются сами, значения
по умолчанию вычисляются (`$last_year`). Заявка уходит в `ItiliumClient`, номер и срок возвращаются сразу.
Статусы забирает фоновая задача раз в 5 минут; смена статуса - уведомление в портале и push. «Повторить» отдаёт
форму с полями прошлой заявки, сотрудник отправляет её сам.

**Главная.** Правила по порядку: стаж меньше 3 месяцев, заявка в «Запрос данных» / «На проверке», 2+ заявки одной
услуги за 3 месяца (предложение добавить в «Избранное»). «Частые» - 2+ заявки за 6 месяцев, иначе популярное
в подразделении, затем в компании. Новости - своей площадки и общие. Баннеры скрываются через `hidden_cards`.

**Помощник.** 5 быстрых кнопок, дерево не глубже 2 уровней (`bot_node`), свободный текст - через rag-service
`/assist` или заглушку. Ответ - черновик заявки («Отправить» / «Изменить»), уточняющий вопрос по одному
недостающему полю, ответ из базы знаний с источником или предложение заявки своими словами / оператора.
Все события - в `bot_event`.

## Внешние системы

| Система | Интерфейс | Сейчас | Переключение |
|---|---|---|---|
| Итилиум | `integrations/itilium.py: ItiliumClient` | `StubItiliumClient`: своя таблица, сам двигает заявки по этапам раз в `STUB_PROGRESS_MINUTES` | `ITILIUM_MODE=http` + реализация `HttpItiliumClient` (после ОВ-8) |
| Оргструктура | `integrations/orgsource.py: OrgSource` | `CsvOrgSource` из `data/demo` | `ORG_SOURCE=ad` + реализация `AdOrgSource` (после ОВ-3, ОВ-7) |
| rag-service | `integrations/rag.py: RagClient` | `StubRagClient` на своём индексе | `RAG_MODE=http`, `RAG_URL` |
| SSO | `api/deps.py` | Вход тестовой персоной | `AUTH_MODE=header`: логин из `X-Remote-User`, который ставит SSO-прокси (Kerberos / ADFS). API должен быть доступен только через этот прокси |
| Web Push | `integrations/push.py` | Без ключей VAPID push пишется в лог | `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY` |

### Контракт rag-service

Портал вызывает:

- `POST {RAG_URL}/search` `{"query": "...", "top_k": 5, "prefix": false}` →
  `{"results": [{"service_id": 1, "relevance": 0.93, "exact": false, "matched_term": "впн"}]}`
- `POST {RAG_URL}/assist` `{"message": "...", "history": [{"role": "user", "text": "..."}], "auto_fields": ["fio", ...], "draft": null}` →
  `{"kind": "service|clarify|answer|free_form|not_found", "service_id": 1, "fields": {}, "missing_fields": [], "question": null, "awaiting_field": null, "answer": null, "source": {"type": "kb", "id": 1, "title": "..."}, "suggested_category_id": null}`

Ключ, если задан, - в заголовке `X-API-Key` (`RAG_API_KEY`). Карточки услуг (ИИ-1) и статьи базы знаний для индекса
rag-service берёт из `GET /api/internal/rag/export` с заголовком `X-Internal-Key`: `service_id` в ответах
rag-service - это id услуг портала.

### Автоответ на письма (ФТ-53, вариант A)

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

## Наблюдаемость

Логи в JSON (`LOG_JSON=true`) с `request_id` (заголовок `X-Request-ID` принимается и возвращается). Метрики
Prometheus на `/metrics`: запросы и время ответа по маршрутам, поиски и пустые выдачи, созданные заявки по каналам,
ответы без rag-service, запуски фоновых задач, push.

## Чего пока нет

- Версии 2 и 3 (признание, кофе-встречи): таблиц и эндпоинтов нет, флаги `MODULE_RECOGNITION` и `MODULE_COFFEE`
  выключены, главная работает без их блоков (КП-6). Карточка руководителя «Команда: N благодарностей» появится
  вместе с модулем признания.
- Настоящие клиенты Итилиума, AD и SSO (этап 9): классы-заготовки бросают `NotImplementedError`.
- Автоответ, вариант B (IMAP + SMTP из портала): ждёт ответа БА о почте.
- Чата с оператором нет: «Позвать оператора» создаёт заявку своими словами с текстом диалога на 1-ю линию.
- Начальная форма слова - стеммер, а не полноценная лемматизация; поиск по смыслу - в rag-service.
- Импорт истории обращений из выгрузки Итилиума (CSV, 42 МБ) не делался: история демо-персон задана в
  `portal/seed/importers.py`.
