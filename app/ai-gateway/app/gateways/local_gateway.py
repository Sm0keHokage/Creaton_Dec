import asyncio
import logging
import math
from typing import Any, Dict, List, Optional, Tuple

import aiohttp

from app.gateways.openai_gateway import OpenAIGateway
from app.gateways.retry import call_with_retry
from app.exceptions import (
    GatewayError,
    GatewayTimeoutError,
    GatewayUnavailableError,
    ProviderNotConfiguredError,
)
from app.schema import LLMProvider, Message, ResponseFormat, UsageInfo
from app.settings import ThinkingControl

logger = logging.getLogger(__name__)


# OpenAI-совместимый сервер в локальной сети (Ollama, vLLM, llama.cpp).
# Ходим напрямую, без прокси; ключ нужен только если сервер его проверяет.
class LocalLLMGateway(OpenAIGateway):
    provider = LLMProvider.LOCAL_RAG

    def __init__(
            self,
            *args,
            provider: Optional[LLMProvider] = None,
            thinking_control: ThinkingControl = ThinkingControl.CHAT_TEMPLATE_KWARGS,
            max_attempts: int = 3,
            embed_model: Optional[str] = None,
            embed_base_url: Optional[str] = None,
            embed_timeout: float = 10.0,
            embed_query_prefix: str = "",
            embed_document_prefix: str = "",
            **kwargs,
    ):
        super().__init__(*args, **kwargs)
        if provider is not None:
            self.provider = provider
        self.thinking_control = ThinkingControl(thinking_control)
        self.max_attempts = max(1, int(max_attempts))
        self.embed_model = embed_model or None
        self.embed_base_url = (embed_base_url or self.base_url).rstrip("/")
        self.embed_timeout = embed_timeout
        self.embed_prefixes = {"query": embed_query_prefix, "document": embed_document_prefix}

    def _get_headers(self) -> Dict:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _apply_thinking(self, payload: Dict[str, Any], disable_thinking: bool) -> None:
        if not disable_thinking:
            return
        if self.thinking_control == ThinkingControl.CHAT_TEMPLATE_KWARGS:
            payload["chat_template_kwargs"] = {"enable_thinking": False}
        elif self.thinking_control == ThinkingControl.REASONING_EFFORT:
            # Ollama переводит это в think=false, модели без рассуждений его просто игнорируют
            payload["reasoning_effort"] = "none"

    async def complete(
            self,
            messages: List[Message],
            model: Optional[str] = None,
            temperature: float = 0.7,
            max_tokens: Optional[int] = None,
            **kwargs,
    ) -> Tuple[str, UsageInfo, str]:
        wire_messages = self._format_messages(messages)
        response_format = kwargs.get("response_format")
        disable_thinking = bool(kwargs.get("disable_thinking", False))
        return await call_with_retry(
            lambda: self._complete_raw(
                wire_messages,
                model,
                temperature,
                max_tokens,
                disable_thinking,
                response_format,
            ),
            max_attempts=self.max_attempts,
            min_wait=1.0,
            max_wait=8.0,
        )

    async def complete_multimodal(
            self,
            messages: List[Dict],
            model: Optional[str] = None,
            temperature: float = 0.7,
            max_tokens: Optional[int] = None,
            disable_thinking: bool = False,
    ) -> Tuple[str, UsageInfo, str]:
        # для чата в админке: сообщения уже в формате OpenAI, могут быть с картинками
        return await self._complete_raw(messages, model, temperature, max_tokens, disable_thinking)

    async def _complete_raw(
            self,
            wire_messages: List[Dict],
            model: Optional[str],
            temperature: float,
            max_tokens: Optional[int],
            disable_thinking: bool = False,
            response_format: Optional[ResponseFormat] = None,
    ) -> Tuple[str, UsageInfo, str]:
        resolved_model = self._resolve_model(model)
        safe_temp = self._clamp_temperature(temperature)
        payload = self._build_chat_payload(
            wire_messages,
            resolved_model,
            safe_temp,
            max_tokens,
            response_format=response_format,
            disable_thinking=disable_thinking,
        )

        data = await self._post_json(self.base_url, "/chat/completions", payload)
        message = data["choices"][0]["message"]
        content = message.get("content")
        if not content:
            # бывает, что reasoning-модель тратит весь max_tokens на рассуждения
            logger.warning(
                f"[{self.provider}] Empty content (finish_reason="
                f"{data['choices'][0].get('finish_reason')}) — "
                f"increase max_tokens, model spent budget on reasoning"
            )
            content = ""

        raw_usage = data.get("usage", {})
        usage = UsageInfo(
            prompt_tokens=raw_usage.get("prompt_tokens", 0),
            completion_tokens=raw_usage.get("completion_tokens", 0),
            total_tokens=raw_usage.get("total_tokens", 0),
        )
        return content, usage, resolved_model

    async def embed(
            self,
            texts: List[str],
            model: Optional[str] = None,
            input_type: str = "document",
    ) -> Tuple[List[List[float]], UsageInfo, str]:
        resolved_model = model or self.embed_model
        if not resolved_model:
            raise ProviderNotConfiguredError(
                f"Embedding model for {self.provider} is not configured (LOCAL_RAG_EMBED_MODEL)"
            )
        prefix = self.embed_prefixes.get(input_type, "")
        payload = {
            "model": resolved_model,
            "input": [prefix + text for text in texts],
            "encoding_format": "float",
        }
        return await call_with_retry(
            lambda: self._embed_raw(payload, resolved_model, len(texts)),
            max_attempts=self.max_attempts,
            min_wait=0.5,
            max_wait=4.0,
        )

    async def _embed_raw(
            self, payload: Dict[str, Any], resolved_model: str, count: int
    ) -> Tuple[List[List[float]], UsageInfo, str]:
        data = await self._post_json(self.embed_base_url, "/embeddings", payload, self.embed_timeout)
        try:
            items = sorted(data["data"], key=lambda item: item["index"])
            vectors = [[float(x) for x in item["embedding"]] for item in items]
        except (KeyError, TypeError, ValueError) as e:
            raise GatewayError(
                f"Local embeddings: unexpected response ({type(e).__name__})", provider=self.provider
            ) from e
        if len(vectors) != count or not vectors[0] or len({len(v) for v in vectors}) != 1:
            raise GatewayError(
                f"Local embeddings: expected {count} vectors of one size, got {len(vectors)}",
                provider=self.provider,
            )
        raw_usage = data.get("usage") or {}
        usage = UsageInfo(
            prompt_tokens=raw_usage.get("prompt_tokens", 0),
            total_tokens=raw_usage.get("total_tokens", 0),
        )
        return [self._unit(v) for v in vectors], usage, data.get("model") or resolved_model

    @staticmethod
    def _unit(vector: List[float]) -> List[float]:
        # Ollama нормирует сама, TEI и vLLM - не всегда: портал считает косинус скалярным произведением
        norm = math.sqrt(sum(x * x for x in vector))
        return [x / norm for x in vector] if norm else vector

    async def _post_json(
            self,
            base_url: str,
            path: str,
            payload: Dict[str, Any],
            total_timeout: Optional[float] = None,
    ) -> Dict[str, Any]:
        timeout = total_timeout or self.timeout
        try:
            session = await self.get_session()
            async with session.post(
                    f"{base_url}{path}",
                    headers=self._get_headers(),
                    json=payload,
                    timeout=aiohttp.ClientTimeout(total=timeout, connect=self.connect_timeout),
            ) as response:
                await self._raise_for_status(response)
                return await response.json()

        # ConnectionTimeoutError наследуется от ServerTimeoutError, поэтому ловим его первым
        except aiohttp.ConnectionTimeoutError as e:
            raise GatewayUnavailableError(
                f"Local LLM at {base_url} is unreachable "
                f"(no connection in {self.connect_timeout}s)",
                provider=self.provider,
            ) from e
        except (aiohttp.ServerTimeoutError, asyncio.TimeoutError) as e:
            raise GatewayTimeoutError(
                f"Local LLM timeout after {timeout}s",
                provider=self.provider
            ) from e
        except aiohttp.ClientConnectionError as e:
            # порт закрыт, хост не резолвится, соединение оборвалось
            raise GatewayUnavailableError(
                f"Local LLM at {base_url} is unavailable: "
                f"{type(e).__name__}: {e}",
                provider=self.provider,
            ) from e
