"""Сервисный портал 2.0: бэкенд. OpenAPI-схема - контракт с фронтендом (/api/openapi.json)."""

import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from portal.config import get_settings
from portal.db import dispose_engine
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

log = logging.getLogger("portal")

API_PREFIX = "/api"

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


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    scheduler = None
    if settings.scheduler_enabled:
        from portal.jobs.scheduler import build_scheduler

        scheduler = build_scheduler()
        scheduler.start()
        log.info("scheduler started")
    yield
    if scheduler is not None:
        scheduler.shutdown(wait=False)
    await close_redis()
    await dispose_engine()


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
        app.include_router(module.router, prefix=API_PREFIX)
    app.include_router(admin.reports_router, prefix=API_PREFIX)
    return app


app = create_app()
