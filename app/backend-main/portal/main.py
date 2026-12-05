"""Сервисный портал 2.0: бэкенд. OpenAPI-схема - контракт с фронтендом (/api/openapi.json)."""

import asyncio
import logging
import time
import uuid
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from fastapi.utils import is_body_allowed_for_status_code
from starlette.exceptions import HTTPException as StarletteHTTPException

from portal.config import get_settings
from portal.db import dispose_engine
from portal.exceptions import FavoriteError, RecognitionError, TicketError
from portal.observability.logging_setup import setup_logging
from portal.observability.metrics import HTTP_LATENCY, HTTP_REQUESTS
from portal.observability.request_id import request_id_var
from portal.redis_client import close_redis
from portal.routers import (
    admin,
    auth,
    bot,
    catalog,
    coffee,
    health,
    internal,
    me,
    merch,
    notifications,
    recognition,
    search,
    team,
    tickets,
)
from portal.schemas.common import ErrorResponse
from portal.services.notifications import start_background_push, stop_background_push
from portal.settings import Settings

log = logging.getLogger("portal")

API_PREFIX = "/api"

# Ключи из .env.example и docker-compose.yml: с ними сессию может подделать любой
DEFAULT_SECRETS = {"", "change-me", "change-me-in-env", "change-me-internal"}

ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    code: {"model": ErrorResponse, "description": description}
    for code, description in (
        (400, "Действие невозможно"),
        (401, "Нужно войти"),
        (403, "Недостаточно прав"),
        (404, "Не найдено или модуль выключен"),
        (409, "Конфликт с текущим состоянием, например не хватает гранул"),
        (422, "Ошибка в данных: в errors - тексты по полям"),
    )
}
UPLOAD_ERRORS: dict[int | str, dict[str, Any]] = {
    413: {"model": ErrorResponse, "description": "Файл слишком большой"},
    415: {"model": ErrorResponse, "description": "Тип файла не поддерживается"},
    429: {"model": ErrorResponse, "description": "Квота неотправленных вложений исчерпана"},
}

# Тексты частых ошибок Pydantic; для остальных остаётся исходное сообщение
VALIDATION_MESSAGES = {
    "missing": "Обязательное поле",
    "string_too_short": "Минимум символов: {min_length}",
    "string_too_long": "Максимум символов: {max_length}",
    "too_short": "Минимум элементов: {min_length}",
    "too_long": "Максимум элементов: {max_length}",
    "greater_than": "Должно быть больше {gt}",
    "greater_than_equal": "Должно быть не меньше {ge}",
    "less_than": "Должно быть меньше {lt}",
    "less_than_equal": "Должно быть не больше {le}",
    "int_parsing": "Нужно целое число",
    "int_type": "Нужно целое число",
    "float_parsing": "Нужно число",
    "string_type": "Нужна строка",
    "string_pattern_mismatch": "Неверный формат",
    "literal_error": "Допустимые значения: {expected}",
    "enum": "Допустимые значения: {expected}",
    "json_invalid": "Тело запроса - не JSON",
}

TAGS = [
    {"name": "Вход", "description": "Демо - выбор тестовой персоны; пилот - SSO"},
    {"name": "Профиль"},
    {"name": "Каталог и главная"},
    {"name": "Поиск"},
    {"name": "Заявки"},
    {"name": "Помощник"},
    {"name": "Уведомления"},
    {"name": "Администрирование"},
    {"name": "Отчёты"},
    {"name": "Признание", "description": "Модуль включается MODULE_RECOGNITION"},
    {"name": "Мерч"},
    {"name": "Команда и лидеры"},
    {"name": "Кофе-встречи", "description": "Модуль включается MODULE_COFFEE"},
    {"name": "Внутренние вызовы", "description": "Заголовок X-Internal-Key"},
    {"name": "Служебное"},
]


def check_security(settings: Settings) -> None:
    """С известными ключами в демо только предупреждаем, при входе через SSO сервис не стартует."""
    if settings.auth_mode not in ("demo", "header"):
        raise RuntimeError(f"AUTH_MODE={settings.auth_mode!r}: допустимы demo и header")
    problems = []
    if settings.secret_key in DEFAULT_SECRETS or len(settings.secret_key) < 32:
        problems.append("SECRET_KEY")
    if settings.internal_api_key and settings.internal_api_key in DEFAULT_SECRETS:
        problems.append("INTERNAL_API_KEY")
    if not settings.internal_api_key:
        log.info("INTERNAL_API_KEY пустой: внутренние вызовы закрыты")
    if not problems:
        return
    message = f"{', '.join(problems)}: ключ по умолчанию или короче 32 символов, задайте случайный в .env"
    if settings.auth_mode == "header":
        raise RuntimeError(message)
    log.warning("%s (AUTH_MODE=demo: запуск разрешён только для демо)", message)


async def warm_vector_index(settings: Settings) -> None:
    """Строит векторный индекс в фоне после старта: первый поиск не ждёт 15 секунд."""
    if not settings.rag_vector_enabled:
        return
    try:
        from portal.db import session_factory
        from portal.integrations.gateway.provider import get_gateway
        from portal.search.holder import get_index
        from portal.search.vector import get_index as get_vector_index

        gateway = get_gateway()
        if gateway is None:
            return
        async with session_factory()() as session:
            index = await get_index(session)
        built = await get_vector_index(index, gateway, settings.rag_vector_model)
        log.info("vector index warmed: services=%s model=%s", len(built.vectors), built.model)
    except Exception as exc:  # noqa: BLE001 - прогрев не должен мешать старту
        log.warning("vector index warmup failed: %r", exc)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    check_security(settings)
    start_background_push()
    vector_task = asyncio.create_task(warm_vector_index(settings))
    scheduler = None
    if settings.scheduler_enabled:
        from portal.jobs.scheduler import build_scheduler

        scheduler = build_scheduler()
        scheduler.start()
        log.info("scheduler started")
    yield
    if scheduler is not None:
        scheduler.shutdown(wait=False)
    vector_task.cancel()
    await stop_background_push()
    await close_redis()
    await dispose_engine()


def _error_response(
    status_code: int, detail: str, errors: dict[str, str] | None = None, headers: dict | None = None
) -> Response:
    if not is_body_allowed_for_status_code(status_code):
        return Response(status_code=status_code, headers=headers)
    # Форма ErrorResponse; errors - только когда есть ошибки полей
    body: dict[str, Any] = {"detail": detail}
    if errors:
        body["errors"] = errors
    return JSONResponse(body, status_code=status_code, headers=headers)


async def http_error(request: Request, exc: StarletteHTTPException) -> Response:
    detail, errors = exc.detail, None
    # Обёртки в routers/*.py кладут ошибки полей внутрь detail: {"detail": ..., "errors": {...}}
    if isinstance(detail, dict):
        detail, errors = detail.get("detail", ""), detail.get("errors")
    return _error_response(exc.status_code, str(detail), errors, getattr(exc, "headers", None))


async def service_error(request: Request, exc: Exception) -> Response:
    """Ошибки сервисов, не перехваченные в эндпоинте, - тот же ответ, что и через HTTPException."""
    return _error_response(exc.status_code, exc.detail, getattr(exc, "errors", None))


def _field(error: dict) -> str:
    loc = [str(part) for part in error.get("loc", ())]
    # Первый элемент - где поле (body, query, path); ошибка всего тела - ключ body
    if len(loc) < 2 or error.get("type") == "json_invalid":
        return loc[0] if loc else "body"
    return ".".join(loc[1:])


def _validation_message(error: dict) -> str:
    message = str(error.get("msg", "")).removeprefix("Value error, ")
    template = VALIDATION_MESSAGES.get(error.get("type", ""))
    if template is None:
        return message
    try:
        return template.format(**error.get("ctx", {}))
    except (KeyError, IndexError):
        return message


async def validation_error(request: Request, exc: RequestValidationError) -> Response:
    errors: dict[str, str] = {}
    for error in exc.errors():
        errors.setdefault(_field(error), _validation_message(error))
    return _error_response(422, "Проверьте поля формы", errors)


def create_app() -> FastAPI:
    settings = get_settings()
    setup_logging(settings.log_level, settings.log_json)
    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        description="Бэкенд Сервисного портала 2.0, версия 1 (MVP). Внешние системы - на заглушках.",
        openapi_url=f"{API_PREFIX}/openapi.json",
        docs_url=f"{API_PREFIX}/docs",
        redoc_url=None,
        openapi_tags=TAGS,
        lifespan=lifespan,
    )
    app.add_exception_handler(StarletteHTTPException, http_error)
    app.add_exception_handler(RequestValidationError, validation_error)
    for error_class in (TicketError, RecognitionError, FavoriteError):
        app.add_exception_handler(error_class, service_error)

    if settings.cors_origin_list:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origin_list,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:16]
        token = request_id_var.set(request_id)
        started = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            response.headers["X-Request-ID"] = request_id
            return response
        except Exception:
            log.exception("unhandled error on %s %s", request.method, request.url.path)
            return JSONResponse(
                {"detail": "Внутренняя ошибка"}, status_code=500, headers={"X-Request-ID": request_id}
            )
        finally:
            route = request.scope.get("route")
            path = getattr(route, "path", "unmatched")
            elapsed = time.perf_counter() - started
            HTTP_REQUESTS.labels(request.method, path, str(status_code)).inc()
            HTTP_LATENCY.labels(request.method, path).observe(elapsed)
            if path not in ("/health", "/metrics"):
                log.info("%s %s -> %s %.0fms", request.method, request.url.path, status_code, elapsed * 1000)
            request_id_var.reset(token)

    app.include_router(health.router)
    for module in (
        auth,
        me,
        catalog,
        search,
        tickets,
        bot,
        notifications,
        admin,
        internal,
        recognition,
        merch,
        team,
        coffee,
    ):
        responses = (ERROR_RESPONSES | UPLOAD_ERRORS) if module is tickets else ERROR_RESPONSES
        app.include_router(module.router, prefix=API_PREFIX, responses=responses)
    app.include_router(admin.reports_router, prefix=API_PREFIX, responses=ERROR_RESPONSES)
    return app


app = create_app()
