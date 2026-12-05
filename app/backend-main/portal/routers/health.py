from fastapi import APIRouter, Depends, Response, status
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from portal.config import get_settings
from portal.db import get_session
from portal.integrations.gateway.provider import get_gateway
from portal.redis_client import get_redis

router = APIRouter(tags=["Служебное"])


@router.get("/health", summary="Сервис жив")
async def health() -> dict:
    return {"status": "ok"}


@router.get("/health/ready", summary="Готовность: БД и Redis")
async def ready(response: Response, session: AsyncSession = Depends(get_session)) -> dict:
    checks = {}
    try:
        await session.execute(text("SELECT 1"))
        checks["db"] = "ok"
    except Exception as exc:  # noqa: BLE001
        checks["db"] = f"error: {exc.__class__.__name__}"
    try:
        await get_redis().ping()
        checks["redis"] = "ok"
    except Exception as exc:  # noqa: BLE001
        checks["redis"] = f"error: {exc.__class__.__name__}"
    gateway = get_gateway()
    if gateway is not None:
        # Без шлюза Помощник отвечает по своей базе, поэтому на готовность это не влияет
        try:
            await gateway.prompt_id()
            providers = (await gateway.health()).get("providers", {})
            local = providers.get(get_settings().ai_gateway_provider, {})
            checks["ai_gateway"] = (
                "ok" if local.get("available") else f"model unavailable: {local.get('error')}"
            )
        except Exception as exc:  # noqa: BLE001
            checks["ai_gateway"] = f"error: {exc}"[:200]
    # Без Redis сервис работает (кэш из БД), без БД - нет
    if checks["db"] != "ok":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {"status": "ok" if checks["db"] == "ok" else "error", "checks": checks}


@router.get("/metrics", include_in_schema=False)
async def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
