# Creaton_Dec: Сервисный портал 2.0

| Проект | Папка | Что это |
|---|---|---|
| Фронтенд | `app/frontend` | React + Vite, в контейнере - nginx со статикой и прокси `/api` на бэкенд |
| Бэкенд | `app/backend-main` | FastAPI: каталог, поиск, заявки, Помощник, признание, кофе-встречи ([README](app/backend-main/README.md)) |
| ai-gateway | `app/ai-gateway` | Шлюз к языковым моделям: локальная модель (Ollama) и внешние API ([README](app/ai-gateway/README.md)) |

У каждого проекта свой `Dockerfile`, весь стенд описан в `docker-compose.yml` в корне.

## Запуск

```bash
cp .env.example .env     # поменять секреты; LOCAL_RAG_BASE_URL - адрес Ollama, если модель есть
docker compose up -d --build
```

| Сервис | Адрес | |
|---|---|---|
| frontend | http://127.0.0.1:8080 | SPA, `/api` проксируется на бэкенд |
| backend | http://127.0.0.1:8000/api/docs | API портала, `/health/ready` - БД, Redis, шлюз |
| ai-gateway | http://127.0.0.1:8100/admin/login | админка шлюза, Swagger - `/docs` |

Порты открыты только на 127.0.0.1. Профиль `--profile proxy` - Xray для внешних API шлюза, нужен `app/ai-gateway/xray.json`.

Что делает compose при старте:

1. `backend-migrate` накатывает миграции; если БД пустая и `DEMO_SEED=true`, загружает демо-данные.
2. `ai-gateway` накатывает свои миграции, `gateway-prompt` заливает промпт Помощника `portal_assistant`.
3. `backend`, `ai-gateway`, `frontend` работают; фоновые задачи бэкенда - внутри `backend`.

## Как бэкенд работает с ai-gateway

```
Помощник (фронт) -> backend /api/bot/message
  backend: свой поиск находит до 5 карточек услуг и до 3 статей базы знаний
        -> ai-gateway POST /api/complete (X-API-Key, prompt portal_assistant, JSON-схема ответа, provider=local_rag)
        -> Ollama (LOCAL_RAG_BASE_URL)
  backend проверяет ответ (услуга только из кандидатов) и показывает черновик заявки, вопрос или ответ по статье
```

- Включается `RAG_MODE=gateway` (по умолчанию в compose). Ключ один: `AI_GATEWAY_API_KEY` - бэкенд шлёт его,
  шлюз пускает по нему (`ALLOWED_API_KEYS`).
- Тексты сотрудников уходят только в `local_rag`: шлюз не переключает явно указанный провайдер на внешний.
- Если шлюз, промпт или модель недоступны, Помощник отвечает по своей базе (без модели); `/health/ready`
  бэкенда показывает состояние шлюза в `checks.ai_gateway`.
- Подсказки и выдача поиска модель не используют: они работают на своём индексе бэкенда.
- Отдельного rag-service с векторным поиском пока нет: если он появится, бэкенд переключается на него
  `RAG_MODE=http` (контракт - в README бэкенда).

## Данные бэкенда

- Первый запуск на пустой БД: оргструктура из `app/backend-main/data/demo/*.csv`, каталог из
  `data/catalog/catalog_2025.xlsx` и структуры каталога в коде, дерево Помощника, новости, демо-заявки,
  благодарности, мерч, кофе-пары.
- Следующие запуски: только миграции. С `SYNC_REFERENCE_DATA=true` (так на демо-стенде) при каждом запуске
  ещё подтягиваются оргструктура, каталог и дерево Помощника - правки CSV и каталога применяются после push.
  Заявки, благодарности и другие данные пользователей не трогаются.
- Вручную: `docker compose exec backend python -m portal.cli sync-reference` (справочники),
  `... seed` (всё демо заново), `... seed --reset` (с очисткой заявок, журналов, благодарностей).
- Новые данные во время работы: через API (админка каталога и синонимов, заявки, благодарности и т. д.).

## CI и деплой (GitHub Actions)

- `ci.yml` - на pull request и push в другие ветки: бэкенд (ruff, pytest на PostgreSQL и Redis), ai-gateway
  (pytest), фронтенд (lint, build), сборка всех образов из общего compose.
- `deploy-dev.yml` - на push в `dev`: те же проверки, затем rsync в `/srv/creaton_dec` и `deploy.sh`.
  Ручной запуск может пропустить проверки.
- `.env` стенда хранится в секрете `ENV_FILE` (всё содержимое файла, формат как в `.env.example`):
  `deploy-dev.yml` перед `deploy.sh` перезаписывает им `.env` на сервере. Пароли баз (`PORTAL_DB_PASSWORD`,
  `GATEWAY_DB_PASSWORD`) менять в нём нельзя: Postgres задаёт их только при создании томов.
- `deploy.sh` (пользователь `deploy`, группа `docker`): если `.env` нет (секрет `ENV_FILE` не задан), при
  первом запуске создаёт его со случайными секретами; поднимает `docker compose up -d --build` и ждёт бэкенд,
  шлюз и фронтенд.
- nginx сервера: `/api/` -> бэкенд, `/` -> фронтенд (пока он не запущен - статическая страница).
  Админка шлюза наружу не открыта: `ssh -L 8100:127.0.0.1:8100 <сервер>`, затем http://localhost:8100/admin/login.

Секреты репозитория: `SSH_HOST`, `SSH_USER`, `SSH_KEY`, `SSH_KNOWN_HOSTS`, `ENV_FILE`.
