import asyncio
import logging
from typing import Any, Dict, List, Optional, Tuple

import aiohttp

from app.gateways.openai_gateway import OpenAIGateway
from app.gateways.retry import call_with_retry
from app.exceptions import GatewayTimeoutError, GatewayUnavailableError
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
            **kwargs,
    ):
        super().__init__(*args, **kwargs)
        if provider is not None:
            self.provider = provider
        self.thinking_control = ThinkingControl(thinking_control)
        self.max_attempts = max(1, int(max_attempts))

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

        try:
            session = await self.get_session()
            async with session.post(
                    f"{self.base_url}/chat/completions",
                    headers=self._get_headers(),
                    json=payload,
            ) as response:
                await self._raise_for_status(response)
                data = await response.json()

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

        # ConnectionTimeoutError наследуется от ServerTimeoutError, поэтому ловим его первым
        except aiohttp.ConnectionTimeoutError as e:
            raise GatewayUnavailableError(
                f"Local LLM at {self.base_url} is unreachable "
                f"(no connection in {self.connect_timeout}s)",
                provider=self.provider,
            ) from e
        except (aiohttp.ServerTimeoutError, asyncio.TimeoutError) as e:
            raise GatewayTimeoutError(
                f"Local LLM timeout after {self.timeout}s",
                provider=self.provider
            ) from e
        except aiohttp.ClientConnectionError as e:
            # порт закрыт, хост не резолвится, соединение оборвалось
            raise GatewayUnavailableError(
                f"Local LLM at {self.base_url} is unavailable: "
                f"{type(e).__name__}: {e}",
                provider=self.provider,
            ) from e
