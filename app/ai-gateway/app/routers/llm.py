import asyncio
import logging
import json
from collections.abc import AsyncIterable
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks, Request as HTTPRequest
from sse_starlette.sse import EventSourceResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.schema import (
    EmbeddingRequest,
    EmbeddingResponse,
    HealthResponse,
    LLMRequest,
    LLMResponse,
    Message,
    MessageRole,
    ProviderHealth,
)
from app.router import LLMRouter
from app.dependencies import get_llm_router, verify_api_key
from app.db.database import get_db_write
from app.db.repositories import PromptRepository
from app.exceptions import (
    AllGatewaysFailedError,
    GatewayError,
    ProviderNotConfiguredError,
)
from app.prompt_renderer import render_prompt, PromptRenderError
from app.services.request_logging import create_request_log
from app.services.circuit_breaker import circuit_breaker

logger = logging.getLogger(__name__)
router = APIRouter(tags=["LLM"])


async def _resolve_prompt(request: LLMRequest, session: AsyncSession) -> LLMRequest:
    if not request.prompt_id:
        return request

    prompt = await PromptRepository.get_by_id(session, request.prompt_id)
    if not prompt:
        raise HTTPException(404, "Prompt not found")

    try:
        rendered = render_prompt(prompt.content, request.prompt_variables)
    except PromptRenderError as e:
        raise HTTPException(422, str(e))

    request.messages.insert(
        0, Message(role=MessageRole.SYSTEM, content=rendered)
    )
    return request


@router.post("/complete", response_model=LLMResponse)
async def complete(
    request: LLMRequest,
    background_tasks: BackgroundTasks,
    http_request: HTTPRequest,
    llm_router: LLMRouter = Depends(get_llm_router),
    api_key: str = Depends(verify_api_key),
    session: AsyncSession = Depends(get_db_write),
):
    request.request_id = request.request_id or getattr(http_request.state, "request_id", None)
    request = await _resolve_prompt(request, session)

    try:
        response = await llm_router.route(request)
    except ProviderNotConfiguredError as e:
        raise HTTPException(400, str(e))
    except GatewayError as e:
        raise HTTPException(502, str(e))
    except AllGatewaysFailedError as e:
        raise HTTPException(status_code=503, detail=str(e))

    background_tasks.add_task(
        create_request_log,
        {
            "source": request.source,
            "provider": response.provider,
            "model": response.model,
            "prompt_id": request.prompt_id,
            "api_key_id": getattr(http_request.state, "api_key_id", None),
            "is_stream": False,
            "prompt_tokens": response.usage.prompt_tokens if response.usage else 0,
            "completion_tokens": response.usage.completion_tokens if response.usage else 0,
            "total_tokens": response.usage.total_tokens if response.usage else 0,
            "latency_ms": response.latency_ms,
            "success": True,
            "request_id": request.request_id,
        }
    )
    return response


@router.post("/stream", response_class=EventSourceResponse)
async def stream_complete(
    request: LLMRequest,
    background_tasks: BackgroundTasks,
    http_request: HTTPRequest,
    llm_router: LLMRouter = Depends(get_llm_router),
    api_key: str = Depends(verify_api_key),
    session: AsyncSession = Depends(get_db_write),
):
    request.request_id = request.request_id or getattr(http_request.state, "request_id", None)
    request = await _resolve_prompt(request, session)
    request.stream = True

    async def event_generator() -> AsyncIterable[dict]:
        log_data = {
            "source": request.source,
            "provider": None,
            "model": None,
            "prompt_id": request.prompt_id,
            "api_key_id": getattr(http_request.state, "api_key_id", None),
            "is_stream": True,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "latency_ms": 0,
            "success": False,
            "error": None,
            "request_id": request.request_id,
        }

        try:
            async for chunk in llm_router.stream_route(request):
                log_data["provider"] = chunk.provider
                log_data["model"] = chunk.model

                if chunk.finished:
                    log_data["success"] = True
                    if chunk.usage:
                        log_data["prompt_tokens"] = chunk.usage.prompt_tokens
                        log_data["completion_tokens"] = chunk.usage.completion_tokens
                        log_data["total_tokens"] = chunk.usage.total_tokens
                    if chunk.latency_ms:
                        log_data["latency_ms"] = chunk.latency_ms

                yield {
                    "data": json.dumps(chunk.model_dump()),
                    "event": "done" if chunk.finished else "chunk"
                }

        except asyncio.CancelledError:
            # клиент отвалился, пишем в лог то, что успели получить
            logger.warning(
                f"[STREAM] Client disconnected | "
                f"source={request.source} | "
                f"provider={log_data['provider']}"
            )
            log_data["error"] = "client_disconnected"
            return

        except (GatewayError, AllGatewaysFailedError) as e:
            log_data["error"] = str(e)
            logger.error(f"[STREAM] Gateway error: {e}")
            yield {
                "data": json.dumps({"error": str(e)}),
                "event": "error"
            }

        finally:
            if log_data["provider"] is None:
                log_data["provider"] = request.provider.value
                log_data["model"] = request.model or "unknown"
            background_tasks.add_task(
                create_request_log,
                log_data,
            )

    return EventSourceResponse(event_generator())


@router.post("/embeddings", response_model=EmbeddingResponse)
async def embeddings(
    request: EmbeddingRequest,
    http_request: HTTPRequest,
    llm_router: LLMRouter = Depends(get_llm_router),
    api_key: str = Depends(verify_api_key),
):
    """Векторы текстов для поиска портала (ИИ-2, ИИ-15). Журнал запросов не пишется: подсказки
    поиска зовут эндпоинт на каждый ввод, число и время запросов видно в метриках /metrics."""
    request.request_id = request.request_id or getattr(http_request.state, "request_id", None)
    try:
        return await llm_router.embed(request)
    except ProviderNotConfiguredError as e:
        raise HTTPException(400, str(e))
    except GatewayError as e:
        raise HTTPException(502, str(e))
    except AllGatewaysFailedError as e:
        raise HTTPException(status_code=503, detail=str(e))


@router.get("/health", response_model=HealthResponse)
async def health_check(
    llm_router: LLMRouter = Depends(get_llm_router),
):
    items = list(llm_router._gateways.items())
    results = await asyncio.gather(
        *[gateway.health_check() for _, gateway in items],
        return_exceptions=True,
    )
    providers = {}
    for (provider, gateway), result in zip(items, results):
        if isinstance(result, Exception):
            available, error = False, str(result)
        else:
            available, error = result
        providers[provider] = ProviderHealth(
            available=available,
            model=gateway.default_model,
            base_url=getattr(gateway, "base_url", None),
            error=error,
            circuit_state=circuit_breaker.state_for(provider).value,
            embed_model=gateway.embed_model,
        )

    all_ok = all(p.available for p in providers.values())
    return HealthResponse(
        status="ok" if all_ok else "degraded",
        providers=providers,
    )
