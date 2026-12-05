from contextlib import asynccontextmanager
from fastapi.middleware.cors import CORSMiddleware
import logging
from fastapi import FastAPI, HTTPException
from fastapi.responses import PlainTextResponse, RedirectResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.routers.llm import router as llm_router
from app.routers.prompts import router as prompts_router
from app.dependencies import get_llm_router
from app.settings import settings
from app.db.database import engine
from app.admin.router import router as admin_router
from app.observability.metrics import MetricsMiddleware, metrics_registry
from app.observability.request_id import RequestIDMiddleware
from app.observability.logging import configure_logging


logger = logging.getLogger(__name__)
configure_logging(structured=settings.STRUCTURED_LOGS, level=settings.LOG_LEVEL)


def validate_runtime_settings() -> None:
    if not settings.AUTH_ENABLED:
        logger.warning(
            "[SECURITY] AUTH_ENABLED=false — API работает без аутентификации!"
        )

    if not settings.IS_PRODUCTION:
        return

    if "*" in settings.ALLOWED_ORIGINS:
        raise RuntimeError(
            "ALLOWED_ORIGINS must not contain '*' in production"
        )

    if not settings.ADMIN.COOKIE_SECURE:
        raise RuntimeError(
            "ADMIN_COOKIE_SECURE must be true in production"
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    validate_runtime_settings()

    router = get_llm_router()
    logger.info(
        f"[STARTUP] LLM Gateway ready | "
        f"providers: {router.get_available_providers()}"
    )

    yield

    for gateway in router._gateways.values():
        await gateway.close()
        logger.info(f"[SHUTDOWN] Closed session for {gateway.provider}")
    get_llm_router.cache_clear()

    await engine.dispose()
    logger.info("[SHUTDOWN] LLM Gateway stopped")


app = FastAPI(
    title="LLM Gateway",
    description="Единый шлюз для OpenAI, Anthropic, Gemini и локальной модели",
    version="1.0.0",
    lifespan=lifespan,
)


@app.exception_handler(HTTPException)
async def http_exception_handler(request, exc: HTTPException):
    # админка кидает 302 с Location, чтобы браузер ушёл на логин
    if exc.status_code == 302 and exc.headers and "Location" in exc.headers:
        return RedirectResponse(
            url=exc.headers["Location"],
            status_code=302
        )
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail},
        headers=exc.headers,
    )


app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.ALLOWED_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)

if settings.METRICS_ENABLED:
    app.add_middleware(MetricsMiddleware)

app.add_middleware(RequestIDMiddleware)

app.mount(
    "/static",
    StaticFiles(directory="app/static"),
    name="static"
)

app.include_router(llm_router, prefix="/api")
app.include_router(prompts_router, prefix="/api")
app.include_router(admin_router)


@app.get("/metrics", response_class=PlainTextResponse, include_in_schema=False)
async def metrics():
    if not settings.METRICS_ENABLED:
        raise HTTPException(status_code=404, detail="Metrics disabled")
    return metrics_registry.render_prometheus()
