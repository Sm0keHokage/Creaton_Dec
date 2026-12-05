import logging
from typing import Any, Dict

from app.db.database import session_local
from app.db.repositories import RequestLogRepository
from app.services.costs import estimate_cost_usd
from app.observability.metrics import metrics_registry

logger = logging.getLogger(__name__)


async def create_request_log(data: Dict[str, Any]) -> None:
    """Persist request log data without tying it to a request-scoped session."""
    try:
        async with session_local.begin() as session:
            if data.get("estimated_cost_usd") is None:
                data["estimated_cost_usd"] = await estimate_cost_usd(
                    session,
                    provider=str(data.get("provider") or ""),
                    model=str(data.get("model") or ""),
                    prompt_tokens=int(data.get("prompt_tokens") or 0),
                    completion_tokens=int(data.get("completion_tokens") or 0),
                )
            metrics_registry.record_tokens(
                provider=str(data.get("provider") or ""),
                model=str(data.get("model") or ""),
                prompt_tokens=int(data.get("prompt_tokens") or 0),
                completion_tokens=int(data.get("completion_tokens") or 0),
            )
            if data.get("estimated_cost_usd") is not None:
                metrics_registry.record_cost(
                    provider=str(data.get("provider") or ""),
                    model=str(data.get("model") or ""),
                    cost_usd=float(data["estimated_cost_usd"]),
                )
            await RequestLogRepository.create(session, data)
    except Exception:
        logger.exception("[REQUEST LOG] Failed to persist request log")
