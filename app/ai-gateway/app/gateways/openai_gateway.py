import json
from typing import Any, AsyncGenerator, Dict, List, Optional, Tuple
import aiohttp

from app.gateways.retry import with_retry
from app.schema import LLMProvider, Message, ResponseFormat, UsageInfo
from app.exceptions import (
    GatewayError,
    GatewayTimeoutError,
    GatewayRateLimitError,
)
from app.gateways.base import BaseLLMGateway
from app.gateways.base import StreamResult


class OpenAIGateway(BaseLLMGateway):
    provider = LLMProvider.OPENAI
    MAX_TEMPERATURE = 2.0

    def _get_headers(self) -> Dict:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    def _build_chat_payload(
            self,
            wire_messages: List[Dict],
            model: str,
            temperature: float,
            max_tokens: Optional[int],
            *,
            stream: bool = False,
            response_format: Optional[ResponseFormat] = None,
            disable_thinking: bool = False,
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "model": model,
            "messages": wire_messages,
            "temperature": temperature,
        }
        if max_tokens:
            payload["max_tokens"] = max_tokens
        if stream:
            payload["stream"] = True
            payload["stream_options"] = {"include_usage": True}
        openai_format = response_format.to_openai() if response_format else None
        if openai_format:
            payload["response_format"] = openai_format
        self._apply_thinking(payload, disable_thinking)
        return payload

    def _apply_thinking(self, payload: Dict[str, Any], disable_thinking: bool) -> None:
        # для gpt-4o нечего выключать, переопределяется в LocalLLMGateway
        return None

    @with_retry(max_attempts=3, min_wait=1.0, max_wait=8.0)
    async def complete(
            self,
            messages: List[Message],
            model: Optional[str] = None,
            temperature: float = 0.7,
            max_tokens: Optional[int] = None,
            **kwargs,
    ) -> Tuple[str, UsageInfo, str]:
        resolved_model = self._resolve_model(model)
        safe_temp = self._clamp_temperature(temperature)
        payload = self._build_chat_payload(
            self._format_messages(messages),
            resolved_model,
            safe_temp,
            max_tokens,
            response_format=kwargs.get("response_format"),
            disable_thinking=bool(kwargs.get("disable_thinking", False)),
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

            content = data["choices"][0]["message"]["content"]
            raw_usage = data.get("usage", {})
            usage = UsageInfo(
                prompt_tokens=raw_usage.get("prompt_tokens", 0),
                completion_tokens=raw_usage.get("completion_tokens", 0),
                total_tokens=raw_usage.get("total_tokens", 0),
            )
            return content, usage, resolved_model

        except aiohttp.ServerTimeoutError:
            raise GatewayTimeoutError(
                f"OpenAI timeout after {self.timeout}s",
                provider=self.provider
            )

    async def stream(
            self,
            messages: List[Message],
            model: Optional[str] = None,
            temperature: float = 0.7,
            max_tokens: Optional[int] = None,
            **kwargs,
    ) -> AsyncGenerator[StreamResult, None]:
        resolved_model = self._resolve_model(model)
        safe_temp = self._clamp_temperature(temperature)
        payload = self._build_chat_payload(
            self._format_messages(messages),
            resolved_model,
            safe_temp,
            max_tokens,
            stream=True,
            response_format=kwargs.get("response_format"),
            disable_thinking=bool(kwargs.get("disable_thinking", False)),
        )
        session = await self.get_session()
        async with session.post(
                f"{self.base_url}/chat/completions",
                headers=self._get_headers(),
                json=payload,
                # без connect лежащий хост ждали бы весь stream_timeout
                timeout=aiohttp.ClientTimeout(
                    total=self.stream_timeout,
                    connect=self.connect_timeout,
                ),
        ) as response:
            await self._raise_for_status(response)
            usage = None

            async for raw_line in response.content:
                line = raw_line.decode().strip()
                if not line.startswith("data: "):
                    continue
                data_str = line[6:]
                if data_str == "[DONE]":
                    break
                try:
                    data = json.loads(data_str)

                    # usage приходит в последнем чанке
                    if data.get("usage"):
                        raw = data["usage"]
                        usage = UsageInfo(
                            prompt_tokens=raw.get("prompt_tokens", 0),
                            completion_tokens=raw.get("completion_tokens", 0),
                            total_tokens=raw.get("total_tokens", 0),
                        )

                    delta = (
                        data["choices"][0]
                        .get("delta", {})
                        .get("content", "")
                    ) if data.get("choices") else ""

                    if delta:
                        yield StreamResult(content=delta)

                except (json.JSONDecodeError, KeyError):
                    continue
            if usage:
                yield StreamResult(content="", usage=usage)

    async def health_check(self) -> Tuple[bool, Optional[str]]:
        try:
            session = await self.get_session()
            async with session.get(
                    f"{self.base_url}/models",
                    headers=self._get_headers(),
                    timeout=aiohttp.ClientTimeout(total=5),
            ) as response:
                if response.status == 200:
                    return True, None
                return False, f"Status: {response.status}"
        except Exception as e:
            return False, str(e)

    async def _raise_for_status(self, response: aiohttp.ClientResponse):
        if response.status == 429:
            raise GatewayRateLimitError(
                "OpenAI rate limit exceeded",
                provider=self.provider,
                status_code=429
            )
        if response.status >= 400:
            text = await response.text()
            raise GatewayError(
                f"OpenAI error {response.status}: {text}",
                provider=self.provider,
                status_code=response.status
            )
