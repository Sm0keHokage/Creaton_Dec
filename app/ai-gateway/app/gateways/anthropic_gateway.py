import json
from typing import AsyncGenerator, Dict, List, Optional, Tuple
import aiohttp

from app.gateways.retry import with_retry
from app.schema import LLMProvider, Message, MessageRole, UsageInfo
from app.exceptions import (
    GatewayError,
    GatewayTimeoutError,
    GatewayRateLimitError,
)
from app.gateways.base import BaseLLMGateway
from app.gateways.base import StreamResult


class AnthropicGateway(BaseLLMGateway):
    provider = LLMProvider.ANTHROPIC
    MAX_TEMPERATURE = 1.0
    ANTHROPIC_VERSION = "2023-06-01"

    def _get_headers(self) -> Dict:
        return {
            "x-api-key": self.api_key,
            "anthropic-version": self.ANTHROPIC_VERSION,
            "Content-Type": "application/json",
        }

    @staticmethod
    def _extract_text(content) -> str:
        if isinstance(content, str):
            return content
        return "\n".join(
            part.get("text", "") for part in content if part.get("type") == "text"
        )

    @staticmethod
    def _to_anthropic_content(content):
        # части в формате OpenAI -> блоки Anthropic (text / image base64)
        if isinstance(content, str):
            return content
        blocks = []
        for part in content:
            part_type = part.get("type")
            if part_type == "text":
                blocks.append({"type": "text", "text": part.get("text", "")})
            elif part_type == "image_url":
                url = part.get("image_url", {}).get("url", "")
                if not url.startswith("data:") or ";base64," not in url:
                    continue
                header, data = url.split(",", 1)
                media_type = header[len("data:"):].split(";")[0] or "image/jpeg"
                blocks.append({
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": media_type,
                        "data": data,
                    },
                })
        return blocks

    def _split_messages(
            self, messages: List[Message]
    ) -> Tuple[Optional[str], List[Dict]]:
        # у Anthropic system передаётся отдельным полем и только текстом
        system = None
        formatted = []
        for msg in messages:
            if msg.role == MessageRole.SYSTEM:
                system = self._extract_text(msg.content)
            else:
                formatted.append({
                    "role": msg.role.value,
                    "content": self._to_anthropic_content(msg.content),
                })
        return system, formatted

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
        system, formatted_messages = self._split_messages(messages)

        payload = {
            "model": resolved_model,
            "messages": formatted_messages,
            "max_tokens": max_tokens or 4096,
            "temperature": safe_temp,
        }
        if system:
            payload["system"] = system

        try:
            session = await self.get_session()
            async with session.post(
                    f"{self.base_url}/messages",
                    headers=self._get_headers(),
                    json=payload,
                    timeout=aiohttp.ClientTimeout(total=self.timeout),
            ) as response:
                await self._raise_for_status(response)
                data = await response.json()

            content = data["content"][0]["text"]
            raw_usage = data.get("usage", {})
            usage = UsageInfo(
                prompt_tokens=raw_usage.get("input_tokens", 0),
                completion_tokens=raw_usage.get("output_tokens", 0),
                total_tokens=(
                        raw_usage.get("input_tokens", 0)
                        + raw_usage.get("output_tokens", 0)
                ),
            )
            return content, usage, resolved_model

        except aiohttp.ServerTimeoutError:
            raise GatewayTimeoutError(
                f"Anthropic timeout after {self.timeout}s",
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
        system, formatted_messages = self._split_messages(messages)
        safe_temp = self._clamp_temperature(temperature)

        payload = {
            "model": resolved_model,
            "messages": formatted_messages,
            "max_tokens": max_tokens or 4096,
            "temperature": safe_temp,
            "stream": True,
        }

        if system:
            payload["system"] = system

        input_tokens = 0
        output_tokens = 0

        session = await self.get_session()
        async with session.post(
                f"{self.base_url}/messages",
                headers=self._get_headers(),
                json=payload,
                timeout=aiohttp.ClientTimeout(total=self.stream_timeout),
        ) as response:
            await self._raise_for_status(response)
            async for raw_line in response.content:
                line = raw_line.decode().strip()
                if not line.startswith("data: "):
                    continue
                try:
                    data = json.loads(line[6:])
                    event_type = data.get("type")
                    if event_type == "message_start":
                        input_tokens = (
                            data.get("message", {})
                            .get("usage", {})
                            .get("input_tokens", 0)
                        )
                    elif event_type == "message_delta":
                        output_tokens = (
                            data.get("usage", {}).get("output_tokens", 0)
                        )
                    elif event_type == "content_block_delta":
                        delta = data.get("delta", {}).get("text", "")
                        if delta:
                            yield StreamResult(content=delta)
                except (json.JSONDecodeError, KeyError):
                    continue
            usage = UsageInfo(
                prompt_tokens=input_tokens,
                completion_tokens=output_tokens,
                total_tokens=input_tokens + output_tokens,
            )
            yield StreamResult(content="", usage=usage)

        self._last_usage = UsageInfo(
            prompt_tokens=input_tokens,
            completion_tokens=output_tokens,
            total_tokens=input_tokens + output_tokens,
        )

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
                "Anthropic rate limit exceeded",
                provider=self.provider,
                status_code=429
            )
        if response.status >= 400:
            text = await response.text()
            raise GatewayError(
                f"Anthropic error {response.status}: {text}",
                provider=self.provider,
                status_code=response.status
            )
