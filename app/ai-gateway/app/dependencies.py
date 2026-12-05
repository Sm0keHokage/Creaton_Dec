import logging
from functools import lru_cache
from fastapi import Depends, HTTPException, Request, Security
from fastapi.security import APIKeyHeader
from sqlalchemy.ext.asyncio import AsyncSession

from app.router import LLMRouter
from app.gateways.openai_gateway import OpenAIGateway
from app.gateways.anthropic_gateway import AnthropicGateway
from app.gateways.gemini_gateway import GeminiGateway
from app.gateways.local_gateway import LocalLLMGateway
from app.schema import LLMProvider
from app.settings import settings
from app.security.rate_limiter import build_rate_limiter
from app.db.database import get_db_write
from app.services.api_keys import verify_db_api_key
from app.observability.metrics import metrics_registry

logger = logging.getLogger(__name__)
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=True)
rate_limiter = build_rate_limiter(settings)


@lru_cache
def get_llm_router() -> LLMRouter:
    gateways = {}

    use_proxy = settings.PROXY.ENABLED
    proxy_url = settings.PROXY.URL

    logger.info(
        f"[INIT] Proxy: enabled={use_proxy}, url={proxy_url}"
    )

    if settings.OPENAI.API_KEY:
        logger.info(f"[INIT] OpenAI gateway with proxy={use_proxy}")
        gateways[LLMProvider.OPENAI] = OpenAIGateway(
            api_key=settings.OPENAI.API_KEY.get_secret_value(),
            base_url=settings.OPENAI.BASE_URL,
            default_model=settings.OPENAI.DEFAULT_MODEL,
            timeout=settings.REQUEST_TIMEOUT_SECONDS,
            stream_timeout=settings.STREAM_TIMEOUT_SECONDS,
            use_proxy=use_proxy,
            proxy_url=proxy_url,
        )

    if settings.ANTHROPIC.API_KEY:
        logger.info(f"[INIT] Anthropic gateway with proxy={use_proxy}")
        gateways[LLMProvider.ANTHROPIC] = AnthropicGateway(
            api_key=settings.ANTHROPIC.API_KEY.get_secret_value(),
            base_url=settings.ANTHROPIC.BASE_URL,
            default_model=settings.ANTHROPIC.DEFAULT_MODEL,
            timeout=settings.REQUEST_TIMEOUT_SECONDS,
            stream_timeout=settings.STREAM_TIMEOUT_SECONDS,
            use_proxy=use_proxy,
            proxy_url=proxy_url,
        )

    if settings.GEMINI.API_KEY:
        logger.info(f"[INIT] Gemini gateway with proxy={use_proxy}")
        gateways[LLMProvider.GEMINI] = GeminiGateway(
            api_key=settings.GEMINI.API_KEY.get_secret_value(),
            base_url=settings.GEMINI.BASE_URL,
            default_model=settings.GEMINI.DEFAULT_MODEL,
            timeout=settings.REQUEST_TIMEOUT_SECONDS,
            stream_timeout=settings.STREAM_TIMEOUT_SECONDS,
            use_proxy=use_proxy,
            proxy_url=proxy_url,
        )

    auto_preferred = []
    if settings.LOCAL_RAG.BASE_URL:
        rag = settings.LOCAL_RAG
        logger.info(
            f"[INIT] Local RAG gateway at {rag.BASE_URL} "
            f"(model={rag.DEFAULT_MODEL}, thinking={rag.THINKING_CONTROL}, "
            f"connect_timeout={rag.CONNECT_TIMEOUT_SECONDS}s, "
            f"attempts={rag.MAX_ATTEMPTS}, in_auto={rag.IN_AUTO}, "
            f"embeddings={rag.EMBED_MODEL or 'off'}, no proxy)"
        )
        gateways[LLMProvider.LOCAL_RAG] = LocalLLMGateway(
            api_key=rag.API_KEY.get_secret_value() if rag.API_KEY else "",
            base_url=rag.BASE_URL.rstrip("/"),
            default_model=rag.DEFAULT_MODEL,
            timeout=rag.TIMEOUT_SECONDS,
            stream_timeout=settings.STREAM_TIMEOUT_SECONDS,
            connect_timeout=rag.CONNECT_TIMEOUT_SECONDS,
            use_proxy=False,
            provider=LLMProvider.LOCAL_RAG,
            thinking_control=rag.THINKING_CONTROL,
            max_attempts=rag.MAX_ATTEMPTS,
            embed_model=rag.EMBED_MODEL,
            embed_base_url=rag.EMBED_BASE_URL,
            embed_timeout=rag.EMBED_TIMEOUT_SECONDS,
            embed_query_prefix=rag.EMBED_QUERY_PREFIX,
            embed_document_prefix=rag.EMBED_DOCUMENT_PREFIX,
        )
        if rag.IN_AUTO:
            auto_preferred.append(LLMProvider.LOCAL_RAG)

    if not gateways:
        raise RuntimeError("No LLM providers configured in .env!")

    return LLMRouter(gateways, auto_preferred=auto_preferred)


async def verify_api_key(
    request: Request,
    key: str = Security(api_key_header),
    session: AsyncSession = Depends(get_db_write),
) -> str:
    if not settings.AUTH_ENABLED:
        principal = "anonymous"
    else:
        db_key = None
        if session is not None:
            db_key = await verify_db_api_key(session, key)

        if db_key:
            request.state.api_key_id = db_key.id
            principal = str(db_key.id)
        elif not settings.ALLOWED_API_KEYS:
            raise HTTPException(
                status_code=500,
                detail=(
                    "AUTH_ENABLED=true but ALLOWED_API_KEYS is empty. "
                    "Configure API keys or set AUTH_ENABLED=false"
                )
            )

        elif not key or key not in settings.ALLOWED_API_KEYS:
            raise HTTPException(
                status_code=403,
                detail="Invalid or missing API key"
            )
        else:
            request.state.api_key_id = None
            principal = key

    if settings.RATE_LIMIT_ENABLED:
        source = request.headers.get("X-Source")
        if not source:
            source = (
                request.headers.get("X-Real-IP")
                or request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
                or (request.client.host if request.client else "unknown")
            )
        rate_key = f"{principal}:{source}"
        result = await rate_limiter.check(rate_key)
        if not result.allowed:
            metrics_registry.record_rate_limit_hit("api")
            raise HTTPException(
                status_code=429,
                detail="Rate limit exceeded",
                headers={"Retry-After": str(result.retry_after_seconds)},
            )

    return principal
