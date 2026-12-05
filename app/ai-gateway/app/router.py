import time
import logging
from typing import Any, AsyncGenerator, Dict, List, Sequence
from app.gateways.base import BaseLLMGateway
from app.schema import (
    EmbeddingRequest, EmbeddingResponse,
    LLMProvider, LLMRequest, LLMResponse,
    StreamChunk, Priority
)
from app.exceptions import (
    AllGatewaysFailedError,
    GatewayError,
    GatewayTimeoutError,
    GatewayUnavailableError,
    ProviderNotConfiguredError,
)
from app.observability.metrics import metrics_registry
from app.services.circuit_breaker import circuit_breaker

logger = logging.getLogger(__name__)

PRIORITY_ORDERS: Dict[Priority, List[LLMProvider]] = {
    Priority.SPEED:    [LLMProvider.GEMINI, LLMProvider.OPENAI, LLMProvider.ANTHROPIC],
    Priority.QUALITY:  [LLMProvider.ANTHROPIC, LLMProvider.OPENAI, LLMProvider.GEMINI],
    Priority.COST:     [LLMProvider.GEMINI, LLMProvider.ANTHROPIC, LLMProvider.OPENAI],
    Priority.BALANCED: [LLMProvider.GEMINI, LLMProvider.OPENAI, LLMProvider.ANTHROPIC],
}


class LLMRouter:
    def __init__(
            self,
            gateways: Dict[LLMProvider, BaseLLMGateway],
            auto_preferred: Sequence[LLMProvider] = (),
    ):
        # auto_preferred идут первыми при provider=auto, до PRIORITY_ORDERS
        self._gateways = gateways
        self._auto_preferred: List[LLMProvider] = list(auto_preferred)
        logger.info(
            f"[LLM ROUTER] Initialized with providers: "
            f"{list(gateways.keys())}"
            + (f" | auto prefers: {self._auto_preferred}" if self._auto_preferred else "")
        )

    def get_available_providers(self) -> List[LLMProvider]:
        return list(self._gateways.keys())

    def get_gateway(self, provider: LLMProvider) -> BaseLLMGateway | None:
        return self._gateways.get(provider)

    def _get_order(self, request: LLMRequest) -> List[LLMProvider]:
        if request.provider != LLMProvider.AUTO:
            return [request.provider]
        base = PRIORITY_ORDERS.get(
            request.priority, PRIORITY_ORDERS[Priority.BALANCED]
        )
        order = self._auto_preferred + [
            p for p in base if p not in self._auto_preferred
        ]
        return [p for p in order if p in self._gateways]

    @staticmethod
    def _generation_kwargs(request: LLMRequest) -> Dict[str, Any]:
        # передаём только то, что задано; шлюзы, которые это не умеют, игнорируют kwargs
        kwargs: Dict[str, Any] = {}
        if request.response_format is not None and not request.response_format.is_text:
            kwargs["response_format"] = request.response_format
        if request.disable_thinking:
            kwargs["disable_thinking"] = True
        return kwargs

    async def route(self, request: LLMRequest) -> LLMResponse:
        order = self._get_order(request)
        if not order:
            raise ProviderNotConfiguredError(
                f"Provider {request.provider} is not configured"
            )

        errors = []
        for provider in order:
            if not circuit_breaker.allow_request(provider):
                errors.append((provider, "Circuit breaker is open"))
                continue
            gateway = self._gateways[provider]
            try:
                start = time.monotonic()
                logger.info(
                    f"[LLM ROUTER] Trying {provider} | "
                    f"source={request.source} | "
                    f"model={request.model or gateway.default_model}"
                )
                resolved_model = request.model or gateway.default_model
                content, usage, model_used = await gateway.complete(
                    messages=request.messages,
                    model=resolved_model,
                    temperature=request.temperature,
                    max_tokens=request.max_tokens,
                    **self._generation_kwargs(request),
                )
                latency = int((time.monotonic() - start) * 1000)
                logger.info(
                    f"[LLM ROUTER] Success {provider} | "
                    f"latency={latency}ms | tokens={usage.total_tokens}"
                )
                metrics_registry.record_provider_attempt(provider.value, "success")
                circuit_breaker.record_success(provider)
                return LLMResponse(
                    content=content,
                    provider=provider,
                    model=model_used,
                    usage=usage,
                    latency_ms=latency,
                    request_id=request.request_id,
                )
            except Exception as e:
                logger.warning(
                    f"[LLM ROUTER] {provider} failed: "
                    f"{type(e).__name__}: {e}"
                )
                errors.append((provider, str(e)))
                metrics_registry.record_provider_attempt(provider.value, "failure")
                circuit_breaker.record_failure(provider)
                # провайдер указан явно - на другой не переключаемся
                if request.provider != LLMProvider.AUTO:
                    raise
                metrics_registry.record_failover(provider.value)

        raise AllGatewaysFailedError(errors)

    async def embed(self, request: EmbeddingRequest) -> EmbeddingResponse:
        """Векторы только у явно указанного провайдера, без failover: векторы одного индекса
        должны быть из одной модели, а тексты сотрудников не должны уйти во внешний API (ИИ-10)."""
        provider = request.provider
        gateway = self._gateways.get(provider)
        if gateway is None:
            raise ProviderNotConfiguredError(f"Provider {provider} is not configured")
        if not circuit_breaker.allow_request(provider):
            raise AllGatewaysFailedError([(provider, "Circuit breaker is open")])
        start = time.monotonic()
        try:
            vectors, usage, model_used = await gateway.embed(
                request.input, model=request.model, input_type=request.input_type.value
            )
        except (GatewayUnavailableError, GatewayTimeoutError) as e:
            # машина с моделью выключена или не отвечает - так же, как для генерации текста
            logger.warning(f"[LLM ROUTER] {provider} embeddings failed: {type(e).__name__}: {e}")
            metrics_registry.record_provider_attempt(provider.value, "failure")
            circuit_breaker.record_failure(provider)
            raise
        except GatewayError as e:
            # ответ с ошибкой (модель не скачана и т. п.) - не повод выключать провайдер для чата
            logger.warning(f"[LLM ROUTER] {provider} embeddings error: {e}")
            metrics_registry.record_provider_attempt(provider.value, "failure")
            raise
        latency = int((time.monotonic() - start) * 1000)
        metrics_registry.record_provider_attempt(provider.value, "success")
        circuit_breaker.record_success(provider)
        logger.info(
            f"[LLM ROUTER] Embeddings {provider} | source={request.source} | "
            f"texts={len(vectors)} | dim={len(vectors[0])} | latency={latency}ms"
        )
        return EmbeddingResponse(
            embeddings=vectors,
            provider=provider,
            model=model_used,
            dimensions=len(vectors[0]),
            usage=usage,
            latency_ms=latency,
            request_id=request.request_id,
        )

    async def stream_route(
            self, request: LLMRequest
    ) -> AsyncGenerator[StreamChunk, None]:
        order = self._get_order(request)
        if not order:
            raise ProviderNotConfiguredError(
                f"Provider {request.provider} is not configured"
            )

        errors = []
        for provider in order:
            if not circuit_breaker.allow_request(provider):
                errors.append((provider, "Circuit breaker is open"))
                continue
            gateway = self._gateways[provider]
            try:
                collected_content = []
                usage = None
                start = time.monotonic()
                resolved_model = request.model or gateway.default_model

                async for stream_result in gateway.stream(
                        messages=request.messages,
                        model=resolved_model,
                        temperature=request.temperature,
                        max_tokens=request.max_tokens,
                        **self._generation_kwargs(request),
                ):
                    if stream_result.usage:
                        usage = stream_result.usage
                    delta = stream_result.content
                    if not delta:
                        continue
                    collected_content.append(delta)
                    yield StreamChunk(
                        delta=delta,
                        provider=provider,
                        model=resolved_model,
                        finished=False,
                    )

                latency = int((time.monotonic() - start) * 1000)

                yield StreamChunk(
                    delta="",
                    provider=provider,
                    model=resolved_model,
                    finished=True,
                    usage=usage,
                    latency_ms=latency,
                    full_content="".join(collected_content),
                )
                metrics_registry.record_provider_attempt(provider.value, "success")
                circuit_breaker.record_success(provider)
                return

            except Exception as e:
                logger.warning(f"[LLM ROUTER] Stream {provider} failed: {e}")
                errors.append((provider, str(e)))
                metrics_registry.record_provider_attempt(provider.value, "failure")
                circuit_breaker.record_failure(provider)
                if request.provider != LLMProvider.AUTO:
                    raise
                metrics_registry.record_failover(provider.value)
                continue

        raise AllGatewaysFailedError(errors)
